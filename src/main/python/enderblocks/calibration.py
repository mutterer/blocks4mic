"""Capture Micro-Manager's active pixel size and camera-to-stage transform."""
import math


def frame_calibration(core, shape, source='Micro-Manager'):
    record = {'calibration_source': source, 'pixel_size_um': None,
              'pixel_to_stage': None, 'micro_manager_pixel_size_affine': None,
              'field_of_view_um': None}
    try:
        value = core.get_pixel_size_um()
        size = float(value)
        if isinstance(value, bool) or not math.isfinite(size) or size <= 0:
            raise ValueError('No valid pixel size for the current hardware configuration')
        record['pixel_size_um'] = size
        record['field_of_view_um'] = {'width': shape[1] * size, 'height': shape[0] * size}
    except Exception as exc:
        record['calibration_error'] = f'Configure Pixel Size Calibration in Micro-Manager: {exc}'
        return record
    try:
        raw = core.get_pixel_size_affine()
        try:
            affine = [float(value) for value in raw]
        except TypeError:
            affine = [float(raw.get(i)) for i in range(raw.size())]
        if len(affine) != 6 or not all(math.isfinite(value) for value in affine):
            raise ValueError('Expected six finite affine coefficients')
        record['micro_manager_pixel_size_affine'] = affine
        # MMCore uses row-major [m00, m01, m02, m10, m11, m12], not
        # java.awt's column-major order. Translation is replaced by the
        # captured stage position at the image center, so use only its linear part.
        xx, xy, yx, yy = affine[0], affine[1], affine[3], affine[4]
        determinant = xx * yy - xy * yx
        column_size, row_size = math.hypot(xx, yx), math.hypot(xy, yy)
        if not math.isfinite(determinant) or abs(determinant) <= 1e-12 * column_size * row_size:
            raise ValueError('Missing or singular affine calibration')
        # Like Micro-Manager's XYNavigator, reject an affine whose scale no
        # longer matches the active objective/binning's pixel size (10% tolerance).
        if abs(math.sqrt(abs(determinant)) - size) > .1 * size:
            raise ValueError('Affine scale does not match the current pixel size')
        record['pixel_to_stage'] = {'xx': xx, 'xy': xy, 'yx': yx, 'yy': yy}
        record['field_of_view_um'] = {'width': shape[1] * column_size,
                                      'height': shape[0] * row_size}
    except Exception as exc:
        record['calibration_error'] = f'Configure the affine transform in Micro-Manager Pixel Size Calibration: {exc}'
    try:
        record['micro_manager_pixel_size_config'] = str(core.get_current_pixel_size_config())
    except Exception:
        pass
    return record
