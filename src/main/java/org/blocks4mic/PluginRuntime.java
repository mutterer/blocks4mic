package org.blocks4mic;

import ij.IJ;
import java.io.*;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.Map;
import java.util.Properties;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;
import org.apposed.appose.Appose;
import org.apposed.appose.Environment;

/** All application resources ship in the JAR; Appose manages the Python environment. */
public class PluginRuntime {
    public final File payload;
    public final Environment environment;

    public PluginRuntime(Map<String, String> workerEnv) throws Exception {
        payload = unpack();
        Properties config = new Properties();
        try (InputStream in = new FileInputStream(new File(payload, "environment.properties"))) {
            config.load(in);
        }
        String name = System.getProperty("blocks4mic.env.name", config.getProperty("name"));
        if (!name.matches("[a-zA-Z0-9][a-zA-Z0-9_.-]*"))
            throw new IllegalArgumentException("Invalid Appose environment name");
        String pythonPaths = new File(payload, "python").getAbsolutePath() + File.pathSeparator
            + new File(payload, "vendor").getAbsolutePath();
        workerEnv.put("PYTHONPATH", pythonPaths);
        System.out.println("Blocks4Mic: preparing Appose environment " + name);
        IJ.showStatus("Blocks4Mic: preparing Python environment (first launch downloads dependencies)...");
        environment = Appose.uv()
            .file(new File(payload, "requirements.txt"))
            .python(config.getProperty("python"))
            .name(name)
            .env(workerEnv)
            .subscribeOutput(PluginRuntime::logEnvironment)
            .subscribeError(PluginRuntime::logEnvironment)
            .subscribeProgress((message, current, maximum) -> {
                IJ.showStatus("Blocks4Mic: " + message);
                if (maximum > 0) IJ.showProgress((double) current / maximum);
            })
            .build();
        System.out.println("Blocks4Mic: environment ready at " + environment.base());
    }

    private static void logEnvironment(String line) {
        String text = line.trim();
        // uv lists hundreds of obsolete Python 2 installers while resolving PyPI.
        // Keep downloads, installation summaries, and actionable errors visible.
        if (!text.isEmpty() && !text.startsWith("WARN Skipping file for "))
            System.out.println("Blocks4Mic environment: " + text);
    }

    private static File unpack() throws Exception {
        byte[] archive;
        try (InputStream in = PluginRuntime.class.getResourceAsStream("/blocks4mic-payload.zip")) {
            if (in == null) throw new IOException("Plugin JAR is missing its Python payload");
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[65536];
            int n;
            while ((n = in.read(buffer)) != -1) out.write(buffer, 0, n);
            archive = out.toByteArray();
        }
        StringBuilder hash = new StringBuilder();
        for (byte b : MessageDigest.getInstance("SHA-256").digest(archive)) hash.append(String.format("%02x", b & 255));
        String cache = System.getenv("XDG_CACHE_HOME");
        Path root = Paths.get(cache == null || cache.isEmpty()
            ? new File(System.getProperty("user.home"), ".cache").getAbsolutePath() : cache, "blocks4mic-appose");
        Files.createDirectories(root);
        Path target = root.resolve(hash.toString());
        try (FileChannel channel = FileChannel.open(root.resolve(hash + ".lock"),
                StandardOpenOption.CREATE, StandardOpenOption.WRITE);
             FileLock lock = channel.lock()) {
            if (Files.isRegularFile(target.resolve(".complete"))) return target.toFile();
            Path staging = Files.createTempDirectory(root, "extract-");
            boolean installed = false;
            try {
                try (ZipInputStream zip = new ZipInputStream(new ByteArrayInputStream(archive))) {
                    ZipEntry entry;
                    while ((entry = zip.getNextEntry()) != null) {
                        Path file = staging.resolve(entry.getName()).normalize();
                        if (!file.startsWith(staging)) throw new IOException("Invalid payload path");
                        if (entry.isDirectory()) Files.createDirectories(file);
                        else {
                            Files.createDirectories(file.getParent());
                            Files.copy(zip, file, StandardCopyOption.REPLACE_EXISTING);
                        }
                    }
                }
                Files.write(staging.resolve(".complete"), hash.toString().getBytes("UTF-8"));
                Files.move(staging, target, StandardCopyOption.ATOMIC_MOVE);
                installed = true;
            } finally {
                if (!installed) {
                    try (java.util.stream.Stream<Path> paths = Files.walk(staging)) {
                        paths.sorted(java.util.Comparator.reverseOrder()).forEach(path -> {
                            try { Files.deleteIfExists(path); } catch (IOException ignored) {}
                        });
                    }
                }
            }
        }
        return target.toFile();
    }
}
