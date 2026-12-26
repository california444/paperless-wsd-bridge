#!/usr/bin/env python3
# -*- encoding: utf-8 -*-
"""Rotates the back sides of automatic duplex scans, which some scanners deliver upside down."""

from PIL import Image

ALLOWED_ROTATIONS = (0, 180)


def rotate_backs(profile):
    """Return the validated rotate_backs option of a profile. Raises ValueError if it is invalid."""
    value = profile.get("rotate_backs", 0)
    # YAML true/false are ints in Python, and False would pass as 0
    if isinstance(value, bool) or value not in ALLOWED_ROTATIONS:
        raise ValueError("rotate_backs must be 0 or 180, not %r" % (value,))
    return value


def correct_page(img, page_index, input_src, profile):
    """
    Rotate the page if it is a back side of an automatic duplex scan. Lossless, so call it before
    the page is saved as JPEG.

    :param page_index: zero-based position in the scan job; odd pages are back sides
    :param input_src: the source used for the job, which differs from the profile for "Auto"
    """
    if (input_src != "ADFDuplex" or page_index % 2 == 0
            or profile.get("manual_duplex", {}).get("enabled", False)
            or rotate_backs(profile) == 0):
        return img
    return img.transpose(Image.Transpose.ROTATE_180)
