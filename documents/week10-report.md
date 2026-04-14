# Week 10 Report - Preset Metric Node 机制

## 执行摘要

本周核心任务是实现 **Preset Metric Node 机制**，用纯 Python 函数替代 LLM 代码生成来直接注入指标数据到 EntityGraph。这一设计大幅简化了诊断流程，消除了 Update Agent 的 LLM 调用开销，同时通过三级预设系统（内置 > YAML > 通用降级）兼顾了已知指标的优化处理和新指标的自动适配。

### 主要成就

- ✅ **Preset Metric Node 机制**：EntityGraph 初始化时直接从数据库注入指标数据，零 LLM 开销
- ✅ **三级预设系统**：内置预设（18种已知指标）> YAML 预设 > 通用降级
- ✅ **PresetGeneratorAgent**：smolagents 驱动的自动 YAML 配置生成
- ✅ **移除 Time Decay 机制**：简化架构，消除过时节点衰减的复杂逻辑
- ✅ **代码执行示例库**：结构化的代码模板，支持 LLM 按需选用

---

## 1. 设计动机与问题

### 1.1 原有问题

此前 EntityGraph 中的指标节点数据更新依赖 **Update Agent**：

```
EntityGraph.init() → LLM 生成代码 → 沙箱执行 → 结果验证
```

这个流程存在几个问题：

| 问题 | 影响 |
|------|------|
| **LLM 调用开销大** | 每次对话都需要调用 LLM 生成和执行代码，延迟高、成本高 |
| **代码生成不稳定** | LLM 生成的 SQL 可能格式错误或语法问题 |
| **调试困难** | 沙箱执行失败时难以定位根因 |
| **Time Decay 复杂** | 额外的过时衰减逻辑增加系统复杂度 |

### 1.2 设计目标

**Preset Metric Node** 机制的设计目标：

1. **零 LLM 开销**：指标数据直接从数据库查询，无需 LLM 介入
2. **确定性行为**：纯 Python 函数，结果可预测、可调试
3. **自动适配**：新指标自动使用通用预设，无需手动配置
4. **性能优先**：EntityGraph 初始化时一次性注入所有指标数据

---

## 2. 核心架构

### 2.1 三级预设系统

```
┌─────────────────────────────────────────────────────────────┐
│                   MetricPresetRegistry                      │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌─────────────┐   ┌─────────────┐   ┌─────────────┐       │
│  │  Built-in   │ → │    YAML     │ → │  Generic    │       │
│  │  Presets    │   │  Presets    │   │  Fallback   │       │
│  └─────────────┘   └─────────────┘   └─────────────┘       │
│       1st              2nd              3rd                 │
│                                                             │
│  18 种已知指标      用户自定义新指标     完全未知指标         │
│  (无 LLM 调用)      (通过 Agent 生成)    (自动降级)          │
└─────────────────────────────────────────────────────────────┘
```

### 2.2 注入与传播流程（期望行为）

```mermaid
sequenceDiagram
    participant EG as EntityGraph.init()
    participant IR as inject_metric_presets()
    participant REG as MetricPresetRegistry
    participant CRUD as MetricCRUD
    participant DB as Database
    participant RG as Relation Graph
    participant EGEnt as Entity Graph

    IR->>REG: registry.get_presets(metric_name)
    REG-->>IR: [(suffix, preset_func), ...]

    loop 对每个 preset_func
        IR->>CRUD: get_latest_record(db, patient_id, metric_name)
        CRUD->>DB: SELECT ...
        DB-->>CRUD: HealthMetricRecord
        CRUD-->>IR: record

        IR->>IR: build_preset_node_data(record)
        Note over IR: 构建标准化的节点数据<br/>如 preset_v2_latest {value: "140/90"}
    end

    IR-->>EG: preset_nodes[]
    EG->>RG: 创建 relation graph 边<br/>(preset 节点连接到 parent 节点)
    Note over RG: preset_v2_latest → v2

    EG->>EG: _update_weights_from_presets(preset_nodes)
    Note over EG: 清理无关联的 preset 节点

    EG->>EG: _update_weights_from_presets(preset_nodes)
    Note over EG: 调用 update graph 机制<br/>将 preset value 传播到 parent 节点
    EG->>EGEnt: 更新 v2.value = "140/90"
    EG->>EGEnt: 更新 v2.weight, uncertainty
    Note over EGEnt: 最终: v2 有完整 value 数据
```

### 2.3 数据结构

Preset 节点包含以下关键字段：

```python
{
    "id": "preset_{parent_id}_latest",      # 唯一标识
    "name": "Blood Pressure (latest)",       # 显示名称
    "value": "120/80",                       # 指标值
    "metric_name": "Blood Pressure",         # 指标类型
    "source": "preset",                      # 来源标记
    "type": "health_metric",                 # 节点类型
    "parent_entity_id": "bp_entity_001",     # 父实体 ID
    "extracted_at": datetime(...),           # 测量时间
    "uncertainty": 0.3,                      # 不确定性
    "confidential_level": 0.7,               # 置信度
}
```

---

## 3. 内置预设 (Built-in Presets)

### 3.1 支持的指标

| 指标名称 | 预设类型 | 特殊处理 |
|----------|----------|----------|
| Blood Pressure | latest | 复合值处理 |
| Systolic BP | latest | 回退到 BP 复合值 |
| Diastolic BP | latest | 回退到 BP 复合值 |
| Heart Rate | latest | 标准单值 |
| Weight | latest | 标准单值 |
| BMI | latest | 标准单值 |
| Body Temperature | latest | 标准单值 |
| Glucose / Blood Glucose | latest | 标准单值 |
| HbA1c | quarterly | 90 天过期阈值 |
| Creatinine | latest | 标准单值 |
| eGFR | latest | 标准单值 |
| Total Cholesterol | latest | 标准单值 |
| LDL Cholesterol | latest | 标准单值 |
| HDL Cholesterol | latest | 标准单值 |
| Triglycerides | latest | 标准单值 |
| TSH | latest | 标准单值 |

### 3.2 预设函数签名

```python
PresetFunc = Callable[
    [Session, str, str, str, str],  # (db, patient_id, metric_name, parent_id, parent_name)
    dict[str, Any] | None           # 返回节点数据或 None
]
```

---

## 4. YAML 预设系统

### 4.1 配置文件格式

`config/metric/presets.yaml`:

```yaml
presets:
  Uric Acid:
    generated_at: "2026-04-04T10:30:00"
    source: auto
    dimensions:
      - suffix: latest
        description: Most recent measurement
        query_type: latest
        value_extract: |
          return record.value_string or str(record.value_numeric)
        weight: 1.0
      - suffix: average_30d
        description: 30-day average
        query_type: time_range
        days_back: 30
        min_records: 2
        value_extract: |
          # 从时间范围内记录计算平均值
          values = [r.value_numeric for r in records if r.value_numeric]
          return str(sum(values) / len(values)) if values else None
        weight: 0.8
```

### 4.2 PresetFuncFactory

YAML 配置通过 `PresetFuncFactory` 动态编译为可执行的 Python 函数：

```python
def create_preset_funcs_from_yaml(
    metric_name: str,
    dimensions: list[dict]
) -> list[tuple[str, PresetFunc]]:
    # 动态编译 value_extract 代码
    # 返回 [(suffix, preset_func), ...]
```

### 4.3 原子写入与文件锁

`preset_yaml_loader.py` 使用原子写入（临时文件 + rename）和 `fcntl.flock` 确保并发安全。

---

## 5. PresetGeneratorAgent

### 5.1 架构

基于 smolagents `ToolCallingAgent` 的自动配置生成：

```
┌─────────────────────────────────────────────────────────┐
│              PresetGeneratorAgent                       │
├─────────────────────────────────────────────────────────┤
│                                                          │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │
│  │   inspect   │  │   sample    │  │   get       │     │
│  │  _metric    │  │  _metric    │  │  _existing  │     │
│  │  _schema    │  │  _data      │  │  _presets   │     │
│  └─────────────┘  └─────────────┘  └─────────────┘     │
│         ↓               ↓               ↓              │
│         └───────────────┴───────────────┘              │
│                         ↓                                │
│                  ┌─────────────┐                        │
│                  │    save     │                        │
│                  │  _preset    │                        │
│                  │  _config    │                        │
│                  └─────────────┘                        │
└─────────────────────────────────────────────────────────┘
```

### 5.2 工具说明

| 工具 | 功能 |
|------|------|
| `inspect_metric_schema` | 获取指标元数据（记录数、字段、日期范围、组件） |
| `sample_metric_data` | 获取样本记录，理解数据格式 |
| `get_existing_presets` | 列出已有预设，避免重复生成 |
| `save_preset_config` | 保存生成的 YAML 配置 |

### 5.3 后台生成服务

`PresetGenerationService` 管理后台预设生成任务：

```python
class PresetGenerationService:
    """管理后台 metric preset 生成"""
    
    def trigger_generation(self, metric_name: str, patient_id: str):
        """在后台线程中触发预设生成"""
        
    def get_status(self, metric_name: str) -> dict:
        """获取生成状态"""
```

触发时机：API 接收到新的未知指标数据时自动调用。

---

## 6. 移除 Time Decay 机制

### 6.1 移除理由

Time Decay 机制原用于自动降低长期未更新节点的置信度，但：

- **复杂性高**：需要维护额外的衰减计算逻辑
- **效果有限**：Preset 机制已确保数据实时性
- **用户反馈**：临床场景中时间戳本身就是信息，无需额外衰减

### 6.2 移除内容

- `backend/services/time_decay_executor.py`
- `backend/services/update_agents/time_decay_handler.py`
- `tests/unit/test_temporal_decay.py`
- `tests/unit/test_time_decay_handler.py`

---


## 发现的问题（待修复）

- 问题：Preset Value 未传播到 Parent 节点
- time decay机制还没删除干净
- preset 机制有一点点不符合预期



