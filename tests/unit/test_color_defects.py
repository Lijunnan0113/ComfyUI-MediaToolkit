import numpy as np
from mediatoolkit.core.color import extract_neutral_mean, histogram_match, root_features


def test_histogram_identity_preserves_pixel_positions():
    image = np.repeat(np.array([[200, 10], [100, 50]], dtype=np.uint8)[..., None], 3, axis=2)
    np.testing.assert_array_equal(histogram_match(image, image, 1.0), image)


def test_small_neutral_image_uses_available_pixels():
    mean, count = extract_neutral_mean(np.full((8, 8, 3), 0.5), 12.0)
    np.testing.assert_array_equal(mean, [0.5, 0.5, 0.5])
    assert count == 64


def test_root_basis_is_homogeneous_at_every_degree():
    rgb = np.array([[0.2, 0.3, 0.4], [0.1, 0.6, 0.8], [0, 0, 0]])
    for degree in range(1, 5):
        np.testing.assert_allclose(
            root_features(rgb * 0.5, degree),
            root_features(rgb, degree) * 0.5,
            rtol=1e-13,
            atol=1e-15,
        )


def test_dark_uint8_chart_uses_same_normalized_space_as_consumer(monkeypatch):
    import torch
    from mediatoolkit.core import color
    from mediatoolkit.nodes.color.apply_color_correction import ApplyColorCorrection
    from mediatoolkit.nodes.color.compute_color_correction import ComputeColorCorrection

    patches = np.array([[[2, 1, 1], [1, 2, 1], [1, 1, 2]]], dtype=np.uint8)
    image_array = np.repeat(np.repeat(patches, 30, axis=0), 30, axis=1)
    image = torch.from_numpy(image_array.astype(np.float64) / 255).unsqueeze(0)
    monkeypatch.setattr(color, "colour_library", lambda: None)
    outputs = ComputeColorCorrection.execute(image, 1, 1, 3, 1, False, False, "120 60 60\n60 120 60\n60 60 120")
    corrected = ApplyColorCorrection.execute(image, outputs.result[0]).result[0]
    actual = corrected.numpy()[0, 15, [15, 45, 75]] * 255
    expected = np.array([[120, 60, 60], [60, 120, 60], [60, 60, 120]])
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1.00001)
