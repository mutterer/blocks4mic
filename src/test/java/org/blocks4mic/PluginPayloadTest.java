package org.blocks4mic;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.Properties;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;
import org.junit.Test;
import static org.junit.Assert.*;

/** Verify the distributable contains the runtime and its legal notices. */
public class PluginPayloadTest {
    @Test
    public void jarContainsACompletePythonApplication() throws Exception {
        Map<String, byte[]> files = new HashMap<>();
        try (InputStream source = PluginRuntime.class.getResourceAsStream("/blocks4mic-payload.zip")) {
            assertNotNull("Maven must embed the Python payload before compiling tests", source);
            try (ZipInputStream zip = new ZipInputStream(source)) {
                ZipEntry entry;
                while ((entry = zip.getNextEntry()) != null) {
                    if (entry.isDirectory()) continue;
                    ByteArrayOutputStream out = new ByteArrayOutputStream();
                    byte[] buffer = new byte[8192];
                    int n;
                    while ((n = zip.read(buffer)) != -1) out.write(buffer, 0, n);
                    assertNull("Duplicate payload path", files.put(entry.getName(), out.toByteArray()));
                    assertFalse(entry.getName().contains("__pycache__"));
                }
            }
        }
        for (String path : new String[]{"python/blocks4mic_worker.py", "python/blocks4mic_host.py",
            "python/enderblocks/web/index.html", "python/enderblocks/web/vendor/blockly_compressed.js",
            "python/enderblocks/web/vendor/BLOCKLY-LICENSE", "vendor/appose/python_worker.py",
            "vendor/appose-0.12.0.dist-info/licenses/LICENSE.txt", "LICENSE", "THIRD_PARTY_NOTICES.md"})
            assertTrue("Missing payload entry: " + path, files.containsKey(path));
        Properties environment = new Properties();
        environment.load(new ByteArrayInputStream(files.get("environment.properties")));
        assertTrue(environment.getProperty("name").startsWith("blocks4mic-"));
        assertEquals("3.12", environment.getProperty("python"));
        String requirements = new String(files.get("requirements.txt"), StandardCharsets.UTF_8);
        assertTrue(requirements.contains("appose==0.12.0"));
        assertTrue(requirements.contains("PySide6"));
        assertFalse("No machine-specific interpreter config", files.containsKey("python.properties"));
    }
}
