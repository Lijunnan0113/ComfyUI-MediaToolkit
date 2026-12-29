import logging

from comfy_api.latest import ComfyExtension

from .core.api_credentials import protect_prompt_keys, store_key
from .core.psd_upload import register_psd_upload_routes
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
from .nodes.image.generate_image_by_api import GenerateImageByAPI
from .nodes.image.image_max_dimension import GetImageMaxDimension
from .nodes.image.image_stack import StackImagesVertically
from .nodes.image.logo_overlay import OverlayLogoFromFile
from .nodes.image.masked_blend import BlendImagesWithMask
from .nodes.image.match_gemini_aspect_ratio import MatchGeminiAspectRatio
from .nodes.image.resize_image_for_gemini import ResizeImageForGemini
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
from .nodes.psd.build_psd_layers import BuildPSDLayers
from .nodes.psd.combine_psd_units import CombinePSDUnits
from .nodes.psd.filter_psd_layers import FilterPSDLayers
from .nodes.psd.iterate_psd_layers import IteratePSDLayers
from .nodes.psd.load_psd import LoadPSD
from .nodes.psd.psd_background import PSDBackground
from .nodes.psd.psd_image_sequence import ConnectPSDImages
from .nodes.psd.save_psd import SavePSD
from .nodes.segmentation.photoshop_object_selection import PhotoshopObjectSelection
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
from .nodes.workflow.prompt_batch_queue import PromptBatchQueue
from .nodes.workflow.text_switch import SelectNonemptyText

logger = logging.getLogger(__name__)

NODE_CLASSES = (
    MaxIntegers,
    CompareMaskSimilarity,
    CalibrateColorsFromReference,
    SharpenImageEdges,
    SharpenMaskEdges,
    GetImageMaxDimension,
    RemoveBackgroundBiRefNet,
    PhotoshopObjectSelection,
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
    ResizeImageForGemini,
    MatchGeminiAspectRatio,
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
    GenerateImageByAPI,
    LoadPSD,
    BuildPSDLayers,
    FilterPSDLayers,
    IteratePSDLayers,
    ConnectPSDImages,
    PSDBackground,
    CombinePSDUnits,
    SavePSD,
    PromptBatchQueue,
)


async def _store_api_key(request):
    from aiohttp import web

    try:
        if request.content_type != "application/json":
            raise ValueError
        reference = store_key(await request.json())
    except ValueError:
        return web.Response(status=400, text="API Key 保存失败，请重新填写")
    return web.json_response({"reference": reference})


class MediaToolkitExtension(ComfyExtension):
    async def get_node_list(self):
        return list(NODE_CLASSES)

    async def on_load(self):
        try:
            from server import PromptServer

            if PromptServer.instance is not None:
                server = PromptServer.instance
                register_psd_upload_routes(server.app)
                server.add_on_prompt_handler(protect_prompt_keys)
                server.routes.post("/mediatoolkit/api-key")(_store_api_key)
        except ImportError:
            pass  # 离线测试/无宿主环境：server 模块缺失属预期，安全跳过
        except Exception:
            logger.warning("MediaToolkit 路由注册失败（节点注册不受影响）", exc_info=True)
