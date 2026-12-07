package org.blocks4mic;

import groovy.json.JsonOutput;
import ij.CompositeImage;
import ij.ImagePlus;
import ij.ImageStack;
import ij.process.*;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.List;
import java.util.Map;
import org.apposed.appose.NDArray;
import org.apposed.appose.SharedMemory;

/** Attach to Python's allocation using Appose, then copy into ImageJ-owned pixels. */
public class FijiImages {
    public static ImagePlus read(Map<String, Object> descriptor, String title, Object metadata) {
        List<?> shape = (List<?>) descriptor.get("shape");
        if (shape == null || (shape.size() != 2 && shape.size() != 3 && shape.size() != 5))
            throw new IllegalArgumentException("Expected a grayscale, RGB, or XYCZT image");
        boolean nd = shape.size() == 5;
        int height = ((Number) shape.get(nd ? 1 : 0)).intValue(), width = ((Number) shape.get(nd ? 0 : 1)).intValue();
        int channels = shape.size() >= 3 ? ((Number) shape.get(2)).intValue() : 1;
        int slices = nd ? ((Number) shape.get(3)).intValue() : 1;
        int frames = nd ? ((Number) shape.get(4)).intValue() : 1;
        if (height <= 0 || width <= 0 || channels <= 0 || slices <= 0 || frames <= 0 || (!nd && channels != 1 && channels != 3))
            throw new IllegalArgumentException("Invalid image dimensions");
        int count = Math.multiplyExact(height, width);
        String dtype = (String) descriptor.get("dtype");
        NDArray.DType type = NDArray.DType.fromLabel(dtype);
        long bytes = ((Number) descriptor.get("nbytes")).longValue();
        if (bytes != Math.multiplyExact(Math.multiplyExact(Math.multiplyExact((long) count, channels), slices), frames) * type.bytesPerElement())
            throw new IllegalArgumentException("Shared-memory image size mismatch");
        ImagePlus image;
        try (SharedMemory memory = SharedMemory.attach((String) descriptor.get("name"), bytes)) {
            memory.unlinkOnClose(false); // Python remains the owner until acknowledgement.
            NDArray array = new NDArray(type, new NDArray.Shape(NDArray.Shape.Order.C_ORDER,
                nd ? new int[]{width, height, channels, slices, frames} :
                channels == 1 ? new int[]{height, width} : new int[]{height, width, channels}), memory);
            ByteBuffer buffer = array.buffer().order(ByteOrder.LITTLE_ENDIAN);
            if (nd) {
                ImageStack stack = new ImageStack(width, height);
                int elementBytes = type.bytesPerElement();
                for (int t = 0; t < frames; t++)
                    for (int z = 0; z < slices; z++)
                        for (int c = 0; c < channels; c++) {
                            ByteBuffer compact = ByteBuffer.allocate(Math.multiplyExact(count, elementBytes)).order(ByteOrder.LITTLE_ENDIAN);
                            for (int y = 0; y < height; y++)
                                for (int x = 0; x < width; x++) {
                                    long index = ((((long) x * height + y) * channels + c) * slices + z) * frames + t;
                                    int offset = Math.toIntExact(index * elementBytes);
                                    for (int b = 0; b < elementBytes; b++) compact.put(buffer.get(offset + b));
                                }
                            stack.addSlice("C" + (c+1) + " Z" + (z+1) + " T" + (t+1),
                                plane(compact, dtype, width, height, 1, 0));
                        }
                image = new ImagePlus(title, stack);
                image.setDimensions(channels, slices, frames);
                image.setOpenAsHyperStack(true);
                if (channels > 1) image = new CompositeImage(image, CompositeImage.COMPOSITE);
            } else if (channels == 3 && "uint8".equals(dtype)) {
                int[] packed = new int[count];
                for (int p = 0; p < count; p++)
                    packed[p] = ((buffer.get() & 255) << 16) | ((buffer.get() & 255) << 8) | (buffer.get() & 255);
                image = new ImagePlus(title, new ColorProcessor(width, height, packed));
            } else if (channels == 1) {
                image = new ImagePlus(title, plane(buffer, dtype, width, height, 1, 0));
            } else {
                // Preserve 16-bit/float RGB data as three native ImageJ channels.
                ImageStack stack = new ImageStack(width, height);
                for (int channel = 0; channel < channels; channel++)
                    stack.addSlice(new String[]{"Red", "Green", "Blue"}[channel],
                        plane(buffer, dtype, width, height, channels, channel));
                image = new ImagePlus(title, stack);
                image.setDimensions(channels, 1, 1);
                image = new CompositeImage(image, CompositeImage.COMPOSITE);
            }
        }
        image.setProperty("Info", JsonOutput.toJson(metadata));
        if (metadata instanceof Map) {
            Map<?, ?> record = (Map<?, ?>) metadata;
            Object size = record.get("pixel_size_um");
            if (size instanceof Number && Double.isFinite(((Number) size).doubleValue())
                    && ((Number) size).doubleValue() > 0) {
                double pixelWidth = ((Number) size).doubleValue(), pixelHeight = pixelWidth;
                Object field = record.get("field_of_view_um");
                if (field instanceof Map) {
                    Object w = ((Map<?, ?>) field).get("width"), h = ((Map<?, ?>) field).get("height");
                    if (w instanceof Number && h instanceof Number) {
                        pixelWidth = ((Number) w).doubleValue() / image.getWidth();
                        pixelHeight = ((Number) h).doubleValue() / image.getHeight();
                    }
                }
                if (Double.isFinite(pixelWidth) && Double.isFinite(pixelHeight) && pixelWidth > 0 && pixelHeight > 0) {
                    ij.measure.Calibration calibration = image.getCalibration();
                    calibration.setUnit("µm");
                    calibration.pixelWidth = pixelWidth;
                    calibration.pixelHeight = pixelHeight;
                    image.setCalibration(calibration);
                }
            }
        }
        image.resetDisplayRange();
        return image;
    }

    private static ImageProcessor plane(ByteBuffer buffer, String dtype, int width, int height,
                                        int channels, int channel) {
        int count = width * height;
        if ("uint8".equals(dtype)) {
            byte[] pixels = new byte[count];
            for (int p = 0; p < count; p++) pixels[p] = buffer.get(p * channels + channel);
            return new ByteProcessor(width, height, pixels);
        } else if ("uint16".equals(dtype)) {
            short[] pixels = new short[count];
            for (int p = 0; p < count; p++) pixels[p] = buffer.getShort((p * channels + channel) * 2);
            return new ShortProcessor(width, height, pixels, null);
        } else if ("float32".equals(dtype)) {
            float[] pixels = new float[count];
            for (int p = 0; p < count; p++) pixels[p] = buffer.getFloat((p * channels + channel) * 4);
            return new FloatProcessor(width, height, pixels);
        }
        throw new IllegalArgumentException("Unsupported ImageJ pixel type: " + dtype);
    }
}
