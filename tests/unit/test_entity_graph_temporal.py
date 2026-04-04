"""EntityGraph 时间属性功能测试"""
import pytest
from datetime import datetime
from unittest.mock import Mock

from drhyper.core.graph import EntityGraph


@pytest.fixture
def mock_graph_model():
    """Fixture: Mock graph model"""
    return Mock()


@pytest.fixture
def mock_conv_model():
    """Fixture: Mock conversation model"""
    return Mock()


@pytest.fixture
def entity_graph_init(mock_graph_model, mock_conv_model):
    """Fixture: 初始化 EntityGraph（时间属性版本）"""
    # Mock 初始化实体返回值
    mock_graph_model.invoke = Mock(return_value=Mock(
        content='{"entities": [{"id": "v1", "name": "血压", "description": "血压测量", '
                  '"weight": 1.0, "uncertainty": 0.5, "confidential_level": 0.7}]}'
    ))

    # 创建 EntityGraph 实例
    eg = EntityGraph(
        target='测试',
        graph_model=mock_graph_model,
        conv_model=mock_conv_model,
        working_directory='/tmp/test_graph'
    )

    # 初始化图
    eg.init(save=False)
    return eg


class TestEntityGraphTimeAttributes:
    """测试 EntityGraph 节点时间属性"""

    def test_new_node_has_time_attributes(self, entity_graph_init):
        """测试新节点包含时间属性"""
        node_id, node_data = list(entity_graph_init.entity_graph.nodes(data=True))[0]

        # 验证时间属性存在
        assert "extracted_at" in node_data
        assert "last_updated_at" in node_data

        # 验证类型
        assert isinstance(node_data["extracted_at"], datetime)
        assert isinstance(node_data["last_updated_at"], datetime)

    def test_time_attributes_datetime_now(self, entity_graph_init):
        """测试时间属性是当前时间"""
        node_id, node_data = list(entity_graph_init.entity_graph.nodes(data=True))[0]

        now = datetime.now()
        # 允许1秒误差
        assert (node_data["extracted_at"] - now).total_seconds() < 1
        assert (node_data["last_updated_at"] - now).total_seconds() < 1
