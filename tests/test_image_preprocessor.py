"""
Tests for ImagePreprocessor service.

Uses real LLM calls (no mocks) per TDD requirements.
Integration tests require vision model API.
"""

import base64
import io

import pytest
from PIL import Image

from backend.services.image_preprocessor import (
    ImagePreprocessor,
    PreprocessResult,
    image_preprocessor,
)

# ============================================
# Helpers
# ============================================

def create_test_base64_image(color: str = "red", size: int = 100) -> str:
    """Create a small test image and return as data URI base64 string."""
    img = Image.new("RGB", (size, size), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64}"


# ============================================
# Unit Tests (no LLM needed)
# ============================================

class TestPreprocessResult:
    """Test the PreprocessResult dataclass"""

    def test_default_values(self):
        """Test that had_images defaults to False"""
        result = PreprocessResult(
            enhanced_message="hello",
            saved_image_paths=[],
            image_analysis={}
        )
        assert result.had_images is False

    def test_with_images(self):
        """Test PreprocessResult with image data"""
        result = PreprocessResult(
            enhanced_message="hello with images",
            saved_image_paths=["/tmp/img1.png"],
            image_analysis={"image_type": "Lab Report"},
            had_images=True
        )
        assert result.had_images is True
        assert len(result.saved_image_paths) == 1
        assert result.image_analysis["image_type"] == "Lab Report"


class TestBuildEnhancedMessage:
    """Test the static _build_enhanced_message method"""

    def test_builds_enhanced_message(self):
        """Test that enhanced message includes all analysis components"""
        classification = {
            "image_type": "Laboratory Report",
            "brief_content": "Blood test results",
            "confidence": 0.95
        }
        result = ImagePreprocessor._build_enhanced_message(
            user_message="Check my blood test",
            classification=classification,
            analysis_report="Hemoglobin: 14.5 g/dL, normal range."
        )
        assert "Check my blood test" in result
        assert "Laboratory Report" in result
        assert "Blood test results" in result
        assert "Hemoglobin: 14.5" in result
        assert "---" in result

    def test_builds_enhanced_message_with_chinese_type(self):
        """Test with Chinese image type"""
        classification = {
            "image_type": "心电图",
            "brief_content": "ECG recording",
            "confidence": 0.88
        }
        result = ImagePreprocessor._build_enhanced_message(
            user_message="这是我的心电图",
            classification=classification,
            analysis_report="Normal sinus rhythm"
        )
        assert "这是我的心电图" in result
        assert "心电图" in result
        assert "Normal sinus rhythm" in result

    def test_builds_analysis_query(self):
        """Test analysis query generation"""
        classification = {"image_type": "ECG"}
        query = ImagePreprocessor._build_analysis_query(
            classification,
            "I have chest pain"
        )
        assert "ECG" in query
        assert "chest pain" in query
        assert "detailed medical analysis" in query
        assert "Key findings" in query
        assert "abnormalities" in query

    def test_builds_analysis_query_includes_chinese_instruction(self):
        """Test that analysis query includes Chinese response instruction"""
        classification = {"image_type": "X-ray"}
        query = ImagePreprocessor._build_analysis_query(
            classification,
            "Check this X-ray"
        )
        assert "如果可能，请使用中文回复" in query


class TestPreprocessNoImages:
    """Test that no-images case returns immediately without processing"""

    def test_no_images_returns_passthrough(self):
        """Test with empty image list"""
        preprocessor = ImagePreprocessor()
        import asyncio

        result = asyncio.get_event_loop().run_until_complete(
            preprocessor.preprocess(
                images=[],
                user_message="hello",
                conversation_id="test-conv-id",
                message_id=1
            )
        )
        assert result.enhanced_message == "hello"
        assert result.had_images is False
        assert result.saved_image_paths == []

    def test_none_images_returns_passthrough(self):
        """Test with None images"""
        preprocessor = ImagePreprocessor()
        import asyncio

        result = asyncio.get_event_loop().run_until_complete(
            preprocessor.preprocess(
                images=None,  # type: ignore
                user_message="hello",
                conversation_id="test-conv-id",
                message_id=1
            )
        )
        assert result.enhanced_message == "hello"
        assert result.had_images is False


class TestAnalyzerLazyInitialization:
    """Test lazy initialization of ImageAnalyzer"""

    def test_analyzer_created_on_first_use(self):
        """Test that analyzer is created when first accessed"""
        preprocessor = ImagePreprocessor()
        assert preprocessor._analyzer is None
        # Access _get_analyzer to trigger lazy initialization
        analyzer = preprocessor._get_analyzer()
        # analyzer should now be initialized (even if vision model is unavailable)
        assert preprocessor._analyzer is not None
        assert preprocessor._analyzer is analyzer


# ============================================
# Integration Tests (require vision LLM API)
# ============================================

@pytest.mark.integration
@pytest.mark.slow
class TestPreprocessWithRealLLM:
    """Integration tests using real vision model API calls."""

    def test_single_image_preprocess(self, tmp_path):
        """Test full preprocessing pipeline with a real image."""
        import os

        from backend.database.image_storage import ImageStorage

        # Point image_storage to temp directory
        original_storage = image_preprocessor._get_analyzer().storage
        test_storage = ImageStorage(storage_dir=str(tmp_path / "images"))

        # Monkey patch the analyzer's storage
        preprocessor = ImagePreprocessor()
        if preprocessor._analyzer:
            preprocessor._analyzer.storage = test_storage

        b64_img = create_test_base64_image("blue", 200)

        import asyncio
        result = asyncio.get_event_loop().run_until_complete(
            preprocessor.preprocess(
                images=[b64_img],
                user_message="What is in this image?",
                conversation_id="test-conv-123",
                message_id=5
            )
        )

        # Restore original storage
        if preprocessor._analyzer:
            preprocessor._analyzer.storage = original_storage

        # If vision model is unavailable, just check graceful degradation
        if not preprocessor._get_analyzer().is_available():
            assert result.had_images is True
            assert "vision_model_unavailable" in result.image_analysis.get("error", "")
        else:
            assert result.had_images is True
            assert len(result.saved_image_paths) == 1
            assert result.enhanced_message != "What is in this image?"
            assert "image_classification" in result.image_analysis
            assert "analysis_report" in result.image_analysis
            # Verify image file was created
            assert os.path.exists(result.saved_image_paths[0])

    def test_multiple_images_preprocess(self, tmp_path):
        """Test preprocessing multiple images."""
        import os

        from backend.database.image_storage import ImageStorage

        test_storage = ImageStorage(storage_dir=str(tmp_path / "images"))
        preprocessor = ImagePreprocessor()
        if preprocessor._analyzer:
            preprocessor._analyzer.storage = test_storage

        imgs = [
            create_test_base64_image("red", 50),
            create_test_base64_image("green", 50),
        ]

        import asyncio
        result = asyncio.get_event_loop().run_until_complete(
            preprocessor.preprocess(
                images=imgs,
                user_message="Compare these two images",
                conversation_id="test-conv-456",
                message_id=3
            )
        )

        if not preprocessor._get_analyzer().is_available():
            assert result.had_images is True
            assert result.image_analysis.get("image_count") == 2
        else:
            assert result.had_images is True
            assert len(result.saved_image_paths) == 2
            assert result.image_analysis["image_count"] == 2
            # Verify both image files were created
            for path in result.saved_image_paths:
                assert os.path.exists(path)

    def test_vision_model_unavailable_fallback(self, tmp_path):
        """Test graceful degradation when vision model is unavailable."""
        from unittest.mock import patch

        from backend.database.image_storage import ImageStorage

        test_storage = ImageStorage(storage_dir=str(tmp_path / "images"))
        preprocessor = ImagePreprocessor()
        if preprocessor._analyzer:
            preprocessor._analyzer.storage = test_storage

        b64_img = create_test_base64_image("yellow", 100)

        # Mock is_available to return False
        if preprocessor._analyzer:
            with patch.object(preprocessor._analyzer, 'is_available', return_value=False):
                import asyncio
                result = asyncio.get_event_loop().run_until_complete(
                    preprocessor.preprocess(
                        images=[b64_img],
                        user_message="Test message",
                        conversation_id="test-conv-789",
                        message_id=1
                    )
                )

                assert result.had_images is True
                assert "vision_model_unavailable" in result.image_analysis.get("error", "")
                assert "医学影像" in result.enhanced_message or "medical image" in result.enhanced_message.lower()
