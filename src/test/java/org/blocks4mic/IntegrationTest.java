package org.blocks4mic;

import ij.ImageJ;
import ij.ImagePlus;
import ij.ImageListener;
import ij.WindowManager;
import java.io.File;
import java.util.Map;
import java.util.HashMap;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;
import org.apposed.appose.Service;

/** Run in a test JVM with Fiji's jars, not the user's interactive Fiji process. */
public class IntegrationTest {
    public static void main(String[] args) throws Exception {
        boolean gui = args.length > 0 && "gui".equals(args[0]);
        if (!gui) System.setProperty("java.awt.headless", "true");
        net.imagej.patcher.LegacyInjector.preinit();
        AtomicInteger opened = new AtomicInteger();
        ImagePlus.addImageListener(new ImageListener() {
            public void imageOpened(ImagePlus image) { opened.incrementAndGet(); }
            public void imageClosed(ImagePlus image) {}
            public void imageUpdated(ImagePlus image) {}
        });
        Blocks4MicPlugin.Session session = new Blocks4MicPlugin.Session();
        try {
            Service.Task probe = session.service.task("import sys\nimport PySide6, numpy, scipy, tifffile, matplotlib, pycromanager\ntask.outputs['prefix']=sys.prefix\ntask.outputs['python']=sys.executable");
            probe.start().waitFor();
            String prefix = new File(String.valueOf(probe.outputs.get("prefix"))).getCanonicalPath();
            if (!prefix.startsWith(new File(session.environmentBase).getCanonicalPath()))
                throw new AssertionError("Worker used the wrong Python environment: " + probe.outputs);
            System.out.println("Appose-managed Python verified: " + probe.outputs);
            Service.Task task;
            if (gui) {
                new ImageJ(ImageJ.NO_SHOW);
                task = session.launch(true);
            } else {
                String marker = UUID.randomUUID().toString();
                System.setProperty("blocks4mic.host.marker", marker);
                Map<String, Object> inputs = new HashMap<>();
                inputs.put("host_marker", marker);
                task = session.service.task("from blocks4mic_worker import backend_smoke\nbackend_smoke(task, host_marker)", inputs, "main");
                task.listen(session::onEvent);
                task.start();
            }
            task.waitFor();
            if (task.error != null) throw new AssertionError(task.error);
            if (gui) {
                Map<?, ?> status = (Map<?, ?>) task.outputs.get("smoke_status");
                if (status == null || !"completed".equals(status.get("status"))) throw new AssertionError(task.outputs);
                Map<?, ?> results = (Map<?, ?>) task.outputs.get("smoke_results");
                if (results == null || !results.get("number_of_objects").equals(task.outputs.get("getter_count")))
                    throw new AssertionError("Result getter differs: " + task.outputs);
                if (opened.get() != 1) throw new AssertionError("Expected only the explicit show block to open a window, got " + opened);
                ImagePlus shown = WindowManager.getImage("Appose explicit display test");
                if (shown == null || shown.getWidth() != 512 || shown.getHeight() != 512)
                    throw new AssertionError("The explicit display image is missing");
                if (shown.getCalibration().pixelWidth != 1.0 || !"µm".equals(shown.getCalibration().getUnit()))
                    throw new AssertionError("Simulator calibration did not reach Fiji");
                // Displayed pixels must survive release of the Python shared memory.
                if (shown.getProcessor().getMax() <= shown.getProcessor().getMin())
                    throw new AssertionError("Displayed pixels were lost after memory release");
                shown.changes = false;
                java.awt.EventQueue.invokeAndWait(shown::close);
            } else if (!task.outputs.containsKey("custom")) throw new AssertionError(task.outputs);
            if (!gui && opened.get() != 0) throw new AssertionError("Processing opened image windows: " + opened);
            if (!session.service.invalidLines().isEmpty()) throw new AssertionError("Appose protocol corruption: " + session.service.invalidLines());
            System.out.println("Appose " + (gui ? "Qt/Blockly" : "host macro") + " integration passed: " + task.outputs);
        } finally {
            session.close();
        }
        System.exit(0);
    }
}
