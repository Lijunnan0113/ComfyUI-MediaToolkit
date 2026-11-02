from comfy_api.latest import ComfyExtension

from .nodes.color.apply_color_correction import ApplyColorCorrection
from .nodes.color.apply_white_balance import ApplyWhiteBalance
from .nodes.color.calibrate_colors import CalibrateColorsFromReference
from .nodes.color.compute_color_correction import ComputeColorCorrection
from .nodes.color.compute_white_balance import ComputeWhiteBalance
from .nodes.color.match_neutral_colors import MatchNeutralColors
from .nodes.color.rgb_to_hex import RGBToHex
from .nodes.color.sample_corner_rgb import SampleCornerRGB
from .nodes.image.alpha_blend import BlendImageWithAlpha
from .nodes.image.create_rgba_from_mask import CreateRGBAFromMask
from .nodes.image.detail_fusion import FuseImageDetails
from .nodes.image.edge_sharpen import SharpenImageEdges
from .nodes.image.feature_alignment import AlignImagesByFeatures
from .nodes.image.focus_stack import StackImageFocus
from .nodes.image.image_max_dimension import GetImageMaxDimension
from .nodes.image.image_stack import StackImagesVertically
from .nodes.image.logo_overlay import OverlayLogoFromFile
from .nodes.image.masked_blend import BlendImagesWithMask
from .nodes.image.smart_crop import CropImageByMaskCentroid
from .nodes.io.folder_image_loader import LoadImageByFolderIndex
from .nodes.io.folder_lister import ListSubfolders
from .nodes.io.load_rgba import LoadRGBAImage
from .nodes.mask.detect_white_mask_pixel import DetectWhiteMaskPixel
from .nodes.mask.draw_bboxes_mask import DrawBBoxesAndMask
from .nodes.mask.mask_comparison import CompareMaskSimilarity
from .nodes.mask.mask_contour import DrawMaskContour
from .nodes.mask.mask_edge_sharpen import SharpenMaskEdges
from .nodes.mask.mask_expand import ExpandMaskDirections
from .nodes.mask.mask_from_bbox import CreateMaskFromBBoxes
from .nodes.segmentation.remove_background_birefnet import RemoveBackgroundBiRefNet
from .nodes.video.h3_regeneration import (
    FetchH3Regeneration,
    SubmitH3FirstFrameRegeneration,
    SubmitH3ReferenceRegeneration,
    SubmitH3TextRegeneration,
)
from .nodes.video.select_video_with_confirmation import SelectVideoWithConfirmation
from .nodes.workflow.bool_gate import ReturnImageWhenEnabled
from .nodes.workflow.bool_image_switch import SelectImageByBoolean
from .nodes.workflow.bool_switch import SwitchImageWithState
from .nodes.workflow.concatenate_strings import ConcatenateStrings
from .nodes.workflow.delay_data import DelayData
from .nodes.workflow.group_switch import SwitchLabeledImage
from .nodes.workflow.image_detector import SelectImageWithPresence
from .nodes.workflow.image_or_solid import UseImageOrSolidColor
from .nodes.workflow.image_switch import SelectPresentImage
from .nodes.workflow.max_int import MaxIntegers
from .nodes.workflow.optional_image import MarkOptionalImage
from .nodes.workflow.optional_mask import MarkOptionalMask
from .nodes.workflow.priority_selection import SelectImageByPriority
from .nodes.workflow.text_switch import SelectNonemptyText

NODE_CLASSES = (
    MaxIntegers,
    CompareMaskSimilarity,
    CalibrateColorsFromReference,
    SharpenImageEdges,
    SharpenMaskEdges,
    GetImageMaxDimension,
    RemoveBackgroundBiRefNet,
    DrawMaskContour,
    CreateMaskFromBBoxes,
    StackImageFocus,
    AlignImagesByFeatures,
    FuseImageDetails,
    ComputeColorCorrection,
    ApplyColorCorrection,
    ComputeWhiteBalance,
    ApplyWhiteBalance,
    MatchNeutralColors,
    BlendImageWithAlpha,
    OverlayLogoFromFile,
    LoadRGBAImage,
    SelectPresentImage,
    BlendImagesWithMask,
    RGBToHex,
    UseImageOrSolidColor,
    SelectImageWithPresence,
    MarkOptionalImage,
    MarkOptionalMask,
    SwitchImageWithState,
    SwitchLabeledImage,
    SelectImageByPriority,
    SelectImageByBoolean,
    StackImagesVertically,
    ReturnImageWhenEnabled,
    LoadImageByFolderIndex,
    DrawBBoxesAndMask,
    ListSubfolders,
    ExpandMaskDirections,
    SelectNonemptyText,
    CropImageByMaskCentroid,
    SampleCornerRGB,
    SubmitH3TextRegeneration,
    SubmitH3FirstFrameRegeneration,
    SubmitH3ReferenceRegeneration,
    FetchH3Regeneration,
    SelectVideoWithConfirmation,
    ConcatenateStrings,
    DelayData,
    DetectWhiteMaskPixel,
    CreateRGBAFromMask,
)


class MediaToolkitExtension(ComfyExtension):
    async def get_node_list(self):
        return list(NODE_CLASSES)
