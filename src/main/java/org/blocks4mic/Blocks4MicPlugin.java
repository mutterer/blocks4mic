package org.blocks4mic;

import groovy.json.JsonSlurper;
import ij.IJ;
import ij.Prefs;
import ij.ImagePlus;
import ij.WindowManager;
import ij.macro.Interpreter;
import ij.plugin.PlugIn;
import java.io.*;
import java.awt.EventQueue;
import java.util.*;
import java.util.concurrent.*;
import org.apposed.appose.Service;
import org.apposed.appose.TaskEvent;

/** Fiji owns the JVM and macro interpreter; Appose owns the Python/Qt child. */
public class Blocks4MicPlugin implements PlugIn {
    static final String MM_LAUNCHER_PREF = "blocks4mic.micromanager.launcher";
    private static Session session;

    @Override public synchronized void run(String argument) {
        synchronized (Blocks4MicPlugin.class) {
            if ("stop".equals(argument)) {
                if (session != null) session.stop();
                return;
            }
            if (session != null && session.service.isAlive()) {
                IJ.showMessage("Blocks4Mic", "Blocks4Mic is already running. Close its window or use Stop Blocks4Mic before restarting.");
                return;
            }
            try {
                session = new Session();
                session.launch(false);
            } catch (Exception e) {
                IJ.handleException(e);
            }
        }
    }

    public static class Session {
        public final Service service;
        private final ExecutorService macros = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "Blocks4Mic-Fiji-Macros");
            t.setDaemon(true);
            return t;
        });
        private final ConcurrentMap<String, MacroJob> jobs = new ConcurrentHashMap<>();
        private volatile Service.Task application;
        public final String environmentBase;
        public volatile boolean ready;

        public Session() throws Exception {
            Map<String, String> env = new HashMap<>();
            env.put("PYTHONUNBUFFERED", "1");
            // User workflows and caches stay outside the plugin installation.
            String dataDirectory = System.getenv("BLOCKS4MIC_DATA_DIR");
            if (dataDirectory == null || dataDirectory.trim().isEmpty())
                dataDirectory = new File(System.getProperty("user.home"), ".blocks4mic-fiji-appose").getAbsolutePath();
            env.put("BLOCKS4MIC_DATA_DIR", System.getProperty("blocks4mic.state",
                dataDirectory));
            // Only used by automated GUI tests, never enabled by the installed plugin.
            if (Boolean.getBoolean("blocks4mic.offscreen")) {
                env.put("QT_QPA_PLATFORM", "offscreen");
                env.put("QTWEBENGINE_DISABLE_SANDBOX", "1");
                env.put("QT_QUICK_BACKEND", "software");
                env.put("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu");
            }
            PluginRuntime runtime = new PluginRuntime(env);
            environmentBase = runtime.environment.base();
            service = runtime.environment.python();
            service.init("import numpy");
            service.start();
        }

        public Service.Task launch(boolean smoke) {
            Map<String, Object> inputs = new HashMap<>();
            inputs.put("smoke", smoke);
            inputs.put("mm_launcher", Prefs.get(MM_LAUNCHER_PREF, ""));
            application = service.task("from blocks4mic_worker import launch\nlaunch(task, smoke, mm_launcher)", inputs, "main");
            application.listen(this::onEvent);
            application.listen(event -> {
                if (event.responseType.isTerminal()) {
                    if (event.task.error != null) IJ.log("Blocks4Mic: " + event.task.error + "\n" + service.errorLines());
                    Thread cleanup = new Thread(() -> {
                        for (MacroJob job : jobs.values()) job.cancel();
                        service.close();
                        macros.shutdown();
                    }, "Blocks4Mic-Appose-Cleanup");
                    cleanup.setDaemon(true);
                    cleanup.start();
                }
            });
            application.start();
            return application;
        }

        public void onEvent(TaskEvent event) {
            if (event.info == null) return;
            String kind = String.valueOf(event.info.get("kind"));
            if ("ready".equals(kind)) {
                ready = true;
                System.out.println("Blocks4Mic connected to this Fiji instance.");
            } else if ("mm_launcher_success".equals(kind)) {
                Object path = event.info.get("path");
                if (path instanceof String && !((String) path).trim().isEmpty()) {
                    Prefs.set(MM_LAUNCHER_PREF, (String) path);
                    Prefs.savePreferences();
                }
            } else if ("fiji_macro".equals(kind) || "show_image".equals(kind)) {
                String id = String.valueOf(event.info.get("id"));
                MacroJob job = new MacroJob(id, kind, event.info);
                jobs.put(id, job);
                macros.submit(() -> execute(job));
            } else if ("cancel_macro".equals(kind)) {
                MacroJob job = jobs.get(String.valueOf(event.info.get("id")));
                if (job != null) job.cancel();
            }
        }

        private void execute(MacroJob job) {
            Map<String, Object> response = new HashMap<>();
            ImagePlus image = null;
            boolean shown = false;
            try {
                if (job.cancelled) throw new IllegalStateException("Macro cancelled");
                Interpreter current = Interpreter.getInstance();
                if (current != null && !current.done())
                    throw new IllegalStateException("Fiji is already running another macro; finish it before running a Fiji block");
                @SuppressWarnings("unchecked")
                Map<String, Object> descriptor = (Map<String, Object>) job.parameters.get("image");
                image = FijiImages.read(descriptor,
                    String.valueOf(job.parameters.getOrDefault("title", "Blocks4Mic image")),
                    job.parameters.get("metadata"));
                if ("show_image".equals(job.kind)) {
                    final ImagePlus display = image;
                    EventQueue.invokeAndWait(() -> {
                        if (!job.cancelled) display.show();
                    });
                    if (job.cancelled) throw new IllegalStateException("Display cancelled");
                    shown = true;
                    response.put("results", Collections.singletonMap("fiji_image_id", image.getID()));
                    return;
                }
                Interpreter interpreter = new Interpreter();
                interpreter.setIgnoreErrors(true);
                synchronized (job) {
                    if (job.cancelled) throw new IllegalStateException("Macro cancelled");
                    job.interpreter = interpreter;
                }
                // Read the macro variable directly. No log-window or stdout parsing.
                interpreter.runBatchMacro(String.valueOf(job.parameters.get("code")), image);
                if (interpreter.wasError()) throw new IllegalArgumentException(interpreter.getErrorMessage());
                if (job.cancelled) throw new IllegalStateException("Macro cancelled");
                String json = interpreter.getStringVariable("results");
                if (json == null) throw new IllegalArgumentException("Macro must assign a JSON dictionary string to results");
                Object result = new JsonSlurper().parseText(json);
                if (!(result instanceof Map)) throw new IllegalArgumentException("Fiji results must be a JSON dictionary");
                response.put("results", result);
            } catch (Throwable error) {
                response.put("error", error.toString());
            } finally {
                if (!shown && image != null) {
                    image.changes = false;
                    image.close();
                    image.flush();
                }
                WindowManager.setTempCurrentImage(null);
                job.finished = true;
                jobs.remove(job.id);
                reply(job.id, response);
            }
        }

        private void reply(String id, Map<String, Object> response) {
            Map<String, Object> inputs = new HashMap<>();
            inputs.put("request_id", id);
            inputs.put("response", response);
            if (service.isAlive()) {
                service.task("from blocks4mic_host import receive\nreceive(request_id, response)", inputs).start();
            }
        }

        public void stop() {
            for (MacroJob job : jobs.values()) job.cancel();
            if (application != null) application.cancel();
        }

        public void close() {
            stop();
            service.close();
            macros.shutdown();
        }
    }

    private static class MacroJob {
        final String id, kind;
        final Map<String, Object> parameters;
        volatile boolean cancelled;
        volatile boolean finished;
        volatile Interpreter interpreter;
        MacroJob(String id, String kind, Map<String, Object> parameters) {
            this.id = id; this.kind = kind; this.parameters = parameters;
        }
        synchronized void cancel() {
            if (cancelled || finished) return;
            cancelled = true;
            // Repeat until acknowledgement, including cancellation just before run()
            // initializes the interpreter and resets its execution flags.
            Thread abort = new Thread(() -> {
                while (!finished) {
                    Interpreter running = interpreter;
                    if (running != null && !running.done()) running.abortMacro();
                    try { Thread.sleep(25); }
                    catch (InterruptedException e) { return; }
                }
            }, "Blocks4Mic-Macro-Cancel");
            abort.setDaemon(true);
            abort.start();
        }
    }
}
