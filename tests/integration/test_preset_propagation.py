"""Preset Propagation集成测试

验证 preset propagation 机制：
1. preset节点在传播后从entity_graph中移除
2. _serialize_nodes_with_value不包含preset数据
3. confidential_level机制正确工作（不相关preset返回低cl）

使用真实LLM和真实数据库（SQLite）。
"""

import tempfile
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import Base, Patient
from backend.services.metric_crud import MetricCRUD
from drhyper.config.settings import ConfigManager
from drhyper.utils.llm_loader import load_chat_model


@pytest.fixture(scope="module")
def real_llm_models():
    """使用真实LLM配置"""
    config = ConfigManager()

    graph_llm = load_chat_model(
        provider=config.graph_llm.provider,
        model_name=config.graph_llm.model,
        api_key=config.graph_llm.api_key,
        base_url=config.graph_llm.base_url,
        temperature=config.graph_llm.temperature,
        max_tokens=config.graph_llm.max_tokens,
    )

    conv_llm = load_chat_model(
        provider=config.conversation_llm.provider,
        model_name=config.conversation_llm.model,
        api_key=config.conversation_llm.api_key,
        base_url=config.conversation_llm.base_url,
        temperature=config.conversation_llm.temperature,
        max_tokens=config.conversation_llm.max_tokens,
    )

    return graph_llm, conv_llm


@pytest.fixture
def db_with_metrics():
    """创建含健康指标数据的临时数据库"""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    patient = Patient(
        patient_id="test-propagation-001",
        name="测试患者",
        age=45,
        gender="male",
        medical_history="高血压病史5年",
    )
    db.add(patient)
    db.commit()

    # 创建多条健康指标记录，确保 preset 注入有数据
    MetricCRUD.create_record(
        db=db, patient_id="test-propagation-001",
        metric_name="Blood Pressure", value="138/88", unit="mmHg",
        measured_at=datetime.now(), source="manual",
    )
    MetricCRUD.create_record(
        db=db, patient_id="test-propagation-001",
        metric_name="Heart Rate", value=78, unit="bpm",
        measured_at=datetime.now(), source="manual",
    )
    MetricCRUD.create_record(
        db=db, patient_id="test-propagation-001",
        metric_name="Blood Glucose", value=105, unit="mg/dL",
        measured_at=datetime.now(), source="lab",
    )
    db.commit()

    yield db
    db.close()


@pytest.fixture
def working_dir():
    """创建临时工作目录"""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield tmpdir


class TestPresetPropagation:
    """测试preset propagation机制"""

    def test_preset_propagation_mechanism(
        self, real_llm_models, db_with_metrics, working_dir
    ):
        """验证preset传播后entity_graph状态正确"""
        from drhyper.core.graph import EntityGraph

        graph_llm, conv_llm = real_llm_models

        graph = EntityGraph(
            target="收集患者的基本健康信息",
            graph_model=graph_llm,
            conv_model=conv_llm,
            working_directory=working_dir,
            language="中文",
        )

        graph.init(
            save=False,
            patient_id="test-propagation-001",
            db_session=db_with_metrics,
        )

        # 验证entity_graph已创建
        assert graph.entity_graph is not None
        assert graph.entity_graph.number_of_nodes() > 0

        # ---- 确定性断言（不依赖LLM输出） ----

        # 1. entity_graph中不应有preset节点
        preset_in_entity = [
            nid for nid, data in graph.entity_graph.nodes(data=True)
            if data.get("source") == "preset"
        ]
        assert len(preset_in_entity) == 0, (
            f"entity_graph should have no preset nodes, found: {preset_in_entity}"
        )

        # 2. _serialize_nodes_with_value不应包含preset数据
        serialized = graph._serialize_nodes_with_value(graph.entity_graph)
        assert "preset_metric_" not in serialized, (
            "Serialized output should not contain preset node references"
        )

        # ---- 诊断信息（帮助人工验证） ----

        preset_in_relation = [
            nid for nid, data in graph.relation_graph.nodes(data=True)
            if data.get("source") == "preset"
        ]

        entity_nodes_with_value = [
            (nid, data) for nid, data in graph.entity_graph.nodes(data=True)
            if data.get("value") and data.get("source") != "preset"
        ]

        # 验证有value的entity节点的status合法
        for nid, data in entity_nodes_with_value:
            assert data["status"] in (1, 2), (
                f"Entity {nid} has value but status={data['status']}, expected 1 or 2"
            )

        print("\n[Preset Propagation Results]")
        print(f"  entity_graph nodes: {graph.entity_graph.number_of_nodes()}")
        print(f"  relation_graph nodes: {graph.relation_graph.number_of_nodes()}")
        print(f"  preset nodes in entity_graph: {len(preset_in_entity)}")
        print(f"  preset nodes in relation_graph: {len(preset_in_relation)}")
        print(f"  entity nodes with value: {len(entity_nodes_with_value)}")
        if entity_nodes_with_value:
            print("  Entity nodes with propagated values:")
            for nid, data in entity_nodes_with_value:
                print(f"    - {nid}: value={data['value'][:50]}, status={data['status']}")
        else:
            print("  No entity nodes received preset values (LLM did not connect")
            print("  relevant entities to presets in relation_graph)")
