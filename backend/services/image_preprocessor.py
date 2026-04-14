"""
Image Preprocessor Service - Preprocess images before they reach MainAgent

This service wraps DrHyper's ImageAnalyzer to classify and analyze medical images,
then injects the analysis result into the text message. MainAgent remains untouched —
it only processes text.

Architecture:
    Frontend (base64 images)
      → ImagePreprocessor.preprocess()
        → ImageAnalyzer.quick_classify() → classification
        → ImageAnalyzer.analyze()        → analysis_report
        → image_storage.save_base64_images() → disk paths
      → enhanced_message = 原始消息 + 分析结果
      → MainAgent.aprocess_message(enhanced_message)
"""

import asyncio
from dataclasses import dataclass
from typing import Any

from backend.database.image_storage import image_storage
from drhyper.core.image_analyzer import ImageAnalyzer
from drhyper.utils.logging import get_logger

logger = get_logger("ImagePreprocessor")


@dataclass
class PreprocessResult:
    """Result of image preprocessing"""
    enhanced_message: str          # Original message + analysis block
    saved_image_paths: list[str]   # Paths on disk from image_storage
    image_analysis: dict[str, Any] # Metadata for DB: classification + analysis_report
    had_images: bool = False


class ImagePreprocessor:
    """
    Preprocesses images before they reach MainAgent.

    Wraps DrHyper's ImageAnalyzer to classify and analyze medical images,
    then injects the analysis result into the text message.
    """

    def __init__(self):
        self._analyzer: ImageAnalyzer | None = None

    def _get_analyzer(self) -> ImageAnalyzer:
        """Lazy-initialize ImageAnalyzer singleton."""
        if self._analyzer is None:
            self._analyzer = ImageAnalyzer()
            if not self._analyzer.is_available():
                logger.warning("Vision model not available; images will be passed as text only")
        return self._analyzer

    async def preprocess(
        self,
        images: list[str],
        user_message: str,
        conversation_id: str,
        message_id: int
    ) -> PreprocessResult:
        """
        Preprocess images: classify, analyze, save, and build enhanced message.

        Args:
            images: List of base64-encoded image strings (data URI format)
            user_message: Original user text message
            conversation_id: For image file storage
            message_id: For image file naming (tentative, for file naming only)

        Returns:
            PreprocessResult with enhanced message and metadata
        """
        if not images:
            return PreprocessResult(
                enhanced_message=user_message,
                saved_image_paths=[],
                image_analysis={},
                had_images=False
            )

        analyzer = self._get_analyzer()

        # Phase 1: Save images to disk
        saved_paths = await asyncio.to_thread(
            image_storage.save_base64_images,
            conversation_id,
            message_id,
            images
        )

        # Phase 2: Check if vision model is available
        if not analyzer.is_available():
            logger.warning("Vision model unavailable; saving image paths without analysis")
            fallback_text = f"\n\n[用户上传了 {len(images)} 张医学影像，但图像分析服务不可用 / User uploaded {len(images)} medical image(s), but analysis service unavailable]"
            return PreprocessResult(
                enhanced_message=user_message + fallback_text,
                saved_image_paths=saved_paths,
                image_analysis={"error": "vision_model_unavailable", "image_count": len(images)},
                had_images=True
            )

        # Phase 3: Quick classification (lightweight)
        classification = await asyncio.to_thread(
            analyzer.quick_classify,
            images,
            "base64",
            user_message
        )

        # Phase 4: Detailed analysis
        analysis_query = self._build_analysis_query(classification, user_message)
        analysis_report, log_messages = await asyncio.to_thread(
            analyzer.analyze,
            analysis_query,
            images,
            "base64"
        )

        # Phase 5: Build enhanced message
        enhanced = self._build_enhanced_message(
            user_message,
            classification,
            analysis_report
        )

        # Phase 6: Build metadata for DB
        analysis_metadata = {
            "image_count": len(images),
            "image_classification": classification,
            "analysis_report": analysis_report,
            "saved_image_paths": saved_paths,
        }

        logger.info(
            f"Preprocessed {len(images)} image(s) for conversation {conversation_id[:8]}, "
            f"type={classification.get('image_type', 'Unknown')}"
        )

        return PreprocessResult(
            enhanced_message=enhanced,
            saved_image_paths=saved_paths,
            image_analysis=analysis_metadata,
            had_images=True
        )

    @staticmethod
    def _build_analysis_query(classification: dict[str, Any], user_message: str) -> str:
        """Build the detailed analysis query based on classification result."""
        image_type = classification.get("image_type", "Unknown")
        return (
            f"This is a {image_type} uploaded by a patient during a medical consultation.\n"
            f"Patient's message: {user_message}\n\n"
            f"Please provide a detailed medical analysis of this image, including:\n"
            f"1. Key findings / values visible in the image\n"
            f"2. Any abnormalities or concerns\n"
            f"3. Relevant clinical context based on the patient's message\n\n"
            f"Respond in a structured format that a physician can use for diagnosis.\n"
            f"如果可能，请使用中文回复。"
        )

    @staticmethod
    def _build_enhanced_message(
        user_message: str,
        classification: dict[str, Any],
        analysis_report: str
    ) -> str:
        """Inject image analysis into the user message."""
        image_type = classification.get("image_type", "Unknown")
        brief = classification.get("brief_content", "")
        confidence = classification.get("confidence", 0.0)

        analysis_block = (
            f"\n\n---\n"
            f"[医学影像分析 / Medical Image Analysis]\n"
            f"影像类型 / Image Type: {image_type}\n"
            f"简要描述 / Brief: {brief}\n"
            f"分析置信度 / Confidence: {confidence}\n"
            f"详细分析 / Detailed Analysis:\n{analysis_report}\n"
            f"---"
        )

        return user_message + analysis_block


# Singleton instance
image_preprocessor = ImagePreprocessor()
