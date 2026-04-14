# Week 8 Report - Update Agent 实现

## 📋 执行摘要

本周核心任务是实现 **Update Agent** —— 一个基于 LLM 代码生成的 EntityGraph 节点更新系统。Update Agent 负责将数据库中的最新健康指标和症状信息自动同步到 DrHyper EntityGraph 中。时间衰减由独立的 `TimeDecayExecutor` 处理，基于预定义规则计算置信度衰减。

### 主要成就

- ✅ **Update Agent 核心实现**: LLM 驱动的代码生成机制（仅用于 metric 和 symptom 节点更新）
- ✅ **节点类型分类器**: 自动识别 metric、symptom、time_decay 节点
- ✅ **指标名称映射**: DrHyper 节点名与数据库指标名的智能匹配
- ✅ **沙箱执行环境**: 安全的代码执行机制
- ✅ **时间衰减系统**: TimeDecayExecutor 基于规则计算（不使用 LLM）
- ✅ **完整测试覆盖**: 单元测试 + 集成测试 + E2E 测试

## 已完成任务

### 1. Update Agent 核心架构 ✅

#### 1.1 系统架构

```mermaid
graph TB
    subgraph Trigger["更新触发器"]
        ConversationStart[对话开始]
        GetEntityGraph[获取 EntityGraph]
    end

    subgraph UpdateAgent["Update Agent"]
        NodeClassifier[节点类型分类器]
        PromptLoader[提示模板加载器]
        CodeGenerator[LLM 代码生成<br/>仅 metric/symptom]
        CodeExecutor[沙箱代码执行]
        ResultApplier[结果应用器]
    end

    subgraph EntityGraph["EntityGraph"]
        MetricNodes[健康指标节点]
        SymptomNodes[症状节点]
        OtherNodes[其他节点]
    end

    subgraph TimeDecay["时间衰减<br/>(TimeDecayExecutor)"]
        DecayCalculator[衰减计算器<br/>基于规则]
        ConfidenceUpdater[置信度更新器]
    end

    ConversationStart --> GetEntityGraph
    GetEntityGraph --> NodeClassifier

    NodeClassifier --> PromptLoader
    PromptLoader --> CodeGenerator
    CodeGenerator --> CodeExecutor
    CodeExecutor --> ResultApplier
    ResultApplier --> EntityGraph

    EntityGraph --> TimeDecay
    TimeDecay --> DecayCalculator
    DecayCalculator --> ConfidenceUpdater
    ConfidenceUpdater --> EntityGraph

    style UpdateAgent fill:#fff9c4,stroke:#f57f17,stroke-width:2px
    style EntityGraph fill:#e1f5ff,stroke:#01579b,stroke-width:2px
    style TimeDecay fill:#ffcdd2,stroke:#c62828
```

#### 1.2 核心类结构

```python
class UpdateAgent:
    """
    Update Agent using LLM code generation

    Features:
    - LLM-based code generation with retry loop (metric/symptom nodes only)
    - patient_id injected by environment (not in prompt)
    - Metric name mapping for DrHyper node names
    - Abstract node detection and handling
    - Time decay delegated to TimeDecayExecutor
    """

    def __init__(self, db_session: Session, config_path: Optional[str] = None):
        # 初始化 LLM 模型
        self.model = ChatOpenAI(
            model=model_name,
            api_key=self.config.get_api_key(),
            base_url=self.config.get_base_url(),
            temperature=0.7
        )

        # 加载提示模板 (仅 metric 和 symptom)
        self.prompt_templates = self._load_prompt_templates()

    def update_all_nodes(self, entity_graph, patient_id: str) -> Dict[str, int]:
        """更新 EntityGraph 中的所有节点"""

    async def update_all_nodes_async(self, entity_graph, patient_id: str, max_concurrency: int = 5):
        """异步并行更新所有节点"""

    def _update_metric_node(self, entity_graph, node_id: str, metric_name: str, patient_id: str):
        """更新健康指标节点（LLM 代码生成）"""

    def _update_symptom_node(self, entity_graph, node_id: str, patient_id: str):
        """更新症状节点（LLM 代码生成）"""

    def _apply_time_decay(self, entity_graph, node_id: str, node_type: str):
        """应用时间衰减（委托给 TimeDecayExecutor，基于规则计算）"""
```

---

### 2. 节点类型分类系统 ✅

#### 2.1 NodeTypeMatcher

```python
class NodeTypeMatcher:
    """节点类型分类器"""

    @classmethod
    def classify_node(cls, node_data: Dict) -> Tuple[str, Optional[str]]:
        """
        分类节点类型

        Returns:
            Tuple of (node_type, metric_name)
            - node_type: "metric", "symptom", "time_decay"
            - metric_name: 健康指标名称（仅 metric 节点）

        分类优先级:
        1. node.type 字段 → "health_metric" 或 "symptom"
        2. node.metric_name 字段 → metric 节点
        3. node.name 匹配症状关键词 → symptom 节点
        4. node.name 匹配指标关键词 → metric 节点
        5. 默认 → time_decay（仅需时间衰减）
        """
```

#### 2.2 分类规则

| 节点类型 | 识别规则 | 处理方式 |
|----------|----------|----------|
| **metric** | `node.type == "health_metric"` 或 `metric_name` 字段存在，或名称匹配指标关键词 | Update Agent 代码生成 |
| **symptom** | `node.type == "symptom"` 或名称匹配症状关键词 | Update Agent 查询症状 |
| **time_decay** | 默认类型（无匹配） | 仅应用时间衰减 |

#### 2.3 指标名称映射

```python
NODE_TO_METRIC_MAPPING = {
    # 收缩压 variants
    "systolic blood pressure": "Systolic BP",
    "systolic": "Systolic BP",
    "systolic bp": "Systolic BP",

    # 舒张压 variants
    "diastolic blood pressure": "Diastolic BP",
    "diastolic": "Diastolic BP",

    # 血压（组合）
    "blood pressure": "Blood Pressure",
    "bp": "Blood Pressure",

    # 心率 variants
    "heart rate": "Heart Rate",
    "hr": "Heart Rate",
    "pulse": "Heart Rate",

    # 血糖 variants
    "glucose": "Glucose",
    "blood glucose": "Glucose",
    "blood sugar": "Glucose",

    # 其他指标
    "weight": "Weight",
    "bmi": "BMI",
    "total cholesterol": "Total Cholesterol",
}
```

#### 2.4 抽象节点检测

```python
ABSTRACT_NODE_PATTERNS = [
    r"overall health",
    r"general condition",
    r"health status",
    r"medication compliance",
    r"lifestyle factors",
    r"risk factors",
]
```

**抽象节点特征**:
- 无直接数据库记录
- 需要 LLM 推理计算
- 置信度通常较低

---

### 3. LLM 代码生成机制 ✅

#### 3.1 提示模板系统

**指标更新模板** (`backend/prompts/update_agent_metric.txt`):

```
Task: Update health metric node with latest database record

Node Information:
- node_id: {node_id}
- node_name: {node_name}
- metric_name: {metric_name}
- current_value: {current_value}

Database Metadata (for this patient):
{metric_metadata}

Available Database Operations:
- MetricCRUD.get_latest_record(sandbox, patient_id, metric_name)

Generate Python code that:
1. Queries latest record using MetricCRUD
2. Extracts the appropriate value
3. Sets result variables dynamically

Node Status Guidelines:
- status = 2 (high confidence): Record found AND data is valid
- status = 1 (low confidence): Record found BUT has issues
- status = 0 (unknown): No record found OR data is invalid
```

**症状更新模板** (`backend/prompts/update_agent_symptom.txt`):

```
Task: Update symptom node from patient database

Query symptoms using patient_crud.get_symptoms() and update node status.
```

> **注意**: 时间衰减**不使用 LLM 代码生成**，而是由 `TimeDecayExecutor` 直接基于规则计算。

#### 3.2 代码生成流程

```mermaid
sequenceDiagram
    participant UA as UpdateAgent
    participant LLM as LLM Model
    participant Sandbox as 沙箱环境
    participant EG as EntityGraph

    UA->>UA: 1. 分类节点类型
    UA->>UA: 2. 加载提示模板
    UA->>LLM: 3. 生成代码
    LLM-->>UA: Python 代码

    UA->>UA: 4. 验证代码安全性
    alt 代码有效
        UA->>Sandbox: 5. 执行代码
        Sandbox-->>UA: result 字典
        UA->>EG: 6. 应用结果
    else 代码无效
        UA->>UA: 7. 重试 (max 3 次)
    end
```

#### 3.3 代码验证规则

```python
def _validate_code(self, code: str, node_id: str) -> Tuple[bool, Optional[str]]:
    """
    验证生成的代码

    检查项:
    1. 无 return 语句
    2. 无直接 entity_graph 访问
    3. 使用 result 变量
    4. 无危险操作（eval, exec, import 等）
    """
```

#### 3.4 重试机制

```python
def _generate_code_with_retry(self, prompt: str, max_retries: int = 3):
    """
    带重试的代码生成

    Features:
    - 最多 3 次重试
    - 错误反馈给 LLM
    - 记录每次尝试
    """
```

---

### 4. 沙箱执行环境 ✅

#### 4.1 执行环境配置

```python
def _execute_code(self, code: str, patient_id: str) -> Dict[str, Any]:
    """
    在沙箱环境中执行代码

    提供的环境变量:
    - patient_id: 患者 ID（由环境注入，非硬编码）
    - sandbox: 数据库 session
    - MetricCRUD: 健康指标 CRUD 操作
    - patient_crud: 患者 CRUD 操作
    - node_id: 节点 ID
    - datetime: 时间操作模块
    - result: 结果字典（用于回传值）
    """
```

#### 4.2 安全限制

| 限制项 | 说明 |
|--------|------|
| **无 return 语句** | 代码在 exec() 中运行，非函数 |
| **无直接 entity_graph 访问** | 禁止 `entity_graph.nodes` 等操作 |
| **使用 result 变量** | 通过 `result["key"]` 回传值 |
| **无危险操作** | 禁止 eval, exec, os, sys 等 |
| **patient_id 注入** | 由环境提供，非硬编码 |

#### 4.3 结果应用

```python
def _apply_result_to_graph(
    self,
    entity_graph,
    node_id: str,
    result: Dict[str, Any],
    node_type: str
) -> bool:
    """
    将代码执行结果应用到 EntityGraph

    支持的 result 键:
    - node_value: 节点值
    - node_status: 节点置信度 (0, 1, 2)
    - updated: 是否更新成功
    - reason: 失败原因
    - new_confidence: 时间衰减后的置信度
    """
```

---

### 5. 时间衰减系统 ✅

#### 5.1 实现机制

**时间衰减不由 LLM 生成代码**，而是由 `TimeDecayExecutor` 直接基于预定义规则计算。

```python
class TimeDecayExecutor:
    """
    时间衰减执行器
    
    衰减策略:
    - vital_signs: 半衰期 3 天，指数衰减 (血压、心率)
    - lab_metabolism: 半衰期 30 天，指数衰减 (血糖、糖化血红蛋白)
    - symptom: 半衰期 7 天，阶梯衰减 (每周 0.8)
    - default: 半衰期 14 天，指数衰减
    """

    def apply_decay(
        self,
        entity_graph,
        node_id: str,
        node_type: str = "time_decay"
    ) -> float:
        """
        应用时间衰减到节点置信度

        根据节点类型选择衰减策略:
        - metric: 根据指标类型选择半衰期
        - symptom: 阶梯衰减 (每周 0.8)
        - time_decay: 默认指数衰减
        """
```

#### 5.2 衰减策略

| 节点类型 | 衰减方式 | 半衰期/衰减率 | 适用指标 |
|----------|----------|--------------|----------|
| **vital_signs** | 指数衰减 | 半衰期 3 天 | 血压、心率、脉搏 |
| **lab_metabolism** | 指数衰减 | 半衰期 30 天 | 血糖、胆固醇、糖化血红蛋白 |
| **symptom** | 阶梯衰减 | 每周 0.8 | 头痛、发热、咳嗽等症状 |
| **default** | 指数衰减 | 半衰期 14 天 | 其他指标 |

**指数衰减公式**:
```
new_confidence = current_confidence * (0.5 ^ (days_old / half_life))
```

**阶梯衰减公式** (症状):
```
new_confidence = current_confidence * (0.8 ^ weeks_old)
```

#### 5.3 置信度下限

```python
CONFIDENCE_FLOOR = 0.1  # 所有节点置信度不低于 0.1
```

#### 5.4 节点类型衰减差异

| 指标类别 | 半衰期 | 理由 |
|----------|--------|------|
| **生命体征** | 3 天 | 血压、心率等变化快，需快速降低旧数据置信度 |
| **实验室代谢指标** | 30 天 | 血糖、胆固醇等相对稳定，衰减较慢 |
| **症状** | 7 天 (阶梯) | 症状可能持续数天，每周降低 20% 置信度 |
| **其他** | 14 天 | 默认衰减策略 |

---

### 6. 集成点 ✅

#### 6.1 EntityGraphManager 集成

```python
# backend/services/entity_graph_manager.py

def get_or_create_entity_graph(self, conversation_id: str) -> EntityGraph:
    """
    获取或创建 EntityGraph

    自动触发 UpdateAgent 更新:
    1. 加载 EntityGraph
    2. 调用 UpdateAgent.update_all_nodes()
    3. 应用时间衰减
    4. 返回更新后的图
    """
    # Import UpdateAgent here to avoid circular imports
    from backend.services.update_agent import UpdateAgent

    update_agent = UpdateAgent(db)
    stats = update_agent.update_all_nodes(entity_graph, patient_id)

    logger.info(
        f"[conv:{conversation_id[:8]}] UpdateAgent complete: "
        f"{stats['metric_updated']} metrics, "
        f"{stats['symptom_updated']} symptoms, "
        f"{stats['time_decay_applied']} time decay applied"
    )
```

#### 6.2 MainAgent 集成

```python
# backend/agents/main_agent/nodes.py

async def update_graph_tool_node(state: MainAgentState) -> Dict[str, Any]:
    """
    Update Graph 工具节点

    直接路由到 UpdateAgent，跳过 Agent 意图分析
    """
    # 调用 UpdateAgent 更新节点
    # 返回更新后的状态
```

---

### 7. 测试覆盖 ✅

#### 7.1 测试文件结构

| 文件 | 类型 | 说明 |
|------|------|------|
| `tests/unit/test_update_agent.py` | 单元测试 | Mock LLM 测试 |
| `tests/integration/test_update_agent_llm.py` | 集成测试 | 真实 LLM API |
| `tests/integration/test_update_agent_comprehensive.py` | 综合测试 | 完整功能测试 |
| `tests/e2e/test_update_agent_full_workflow.py` | E2E 测试 | 端到端工作流 |
| `tests/test_refactored_update_agent.py` | 重构测试 | 重构后验证 |

#### 7.2 测试覆盖场景

**单元测试**:
- [x] 节点类型分类
- [x] 指标名称映射
- [x] 代码验证
- [x] 时间衰减计算

**集成测试**:
- [x] 指标节点更新
- [x] 症状节点更新
- [x] 代码生成重试
- [x] 沙箱执行

**E2E 测试**:
- [x] 完整对话流程
- [x] 状态保存/恢复
- [x] 多用户并发

#### 7.3 运行测试

```bash
# 运行所有 UpdateAgent 测试
uv run pytest tests/unit/test_update_agent.py -v
uv run pytest tests/integration/test_update_agent_llm.py -v -s
uv run pytest tests/integration/test_update_agent_comprehensive.py -v -s
uv run pytest tests/e2e/test_update_agent_full_workflow.py -v -s

# 使用测试运行器
uv run python tests/integration/run_update_agent_tests.py
```

---

### 8. 关键设计决策 ✅

#### 8.1 patient_id 注入机制

**问题**: DrHyper 生成的 EntityGraph 节点名与数据库指标名不匹配

**解决方案**:
```python
# ❌ 错误：硬编码 patient_id
record = MetricCRUD.get_latest_record(sandbox, "patient-123", "Blood Pressure")

# ✅ 正确：使用环境变量
record = MetricCRUD.get_latest_record(sandbox, patient_id, "Blood Pressure")
```

**优势**:
- 提示模板可复用
- 支持多患者
- 避免提示注入攻击

#### 8.2 结果变量机制

**问题**: 如何安全地获取代码执行结果

**解决方案**:
```python
# 代码生成时使用 result 字典
result["node_value"] = new_value
result["node_status"] = 2
result["updated"] = True

# 执行后读取 result
if result.get("updated"):
    entity_graph.update_node(node_id, value=result["node_value"])
```

**优势**:
- 无返回值依赖
- 显式错误处理
- 易于调试

#### 8.3 抽象节点处理

**问题**: 部分节点无直接数据库记录

**解决方案**:
```python
def _normalize_metric_name(self, node_name: str) -> Tuple[str, bool]:
    """
    Returns:
        Tuple of (normalized_name, is_abstract)
        - is_abstract: True if no direct DB records
    """
    # 检查抽象节点模式
    for pattern in ABSTRACT_NODE_PATTERNS:
        if re.match(pattern, node_name_lower):
            return node_name, True  # 标记为抽象节点
```

**抽象节点示例**:
- "Overall Health Status"
- "Medication Compliance"
- "Lifestyle Factors"

---

## 技术架构

### 数据流

```mermaid
flowchart LR
    A[对话开始] --> B[获取 EntityGraph]
    B --> C[UpdateAgent 初始化]
    C --> D[遍历节点]

    D --> E{节点类型？}
    E -->|metric| F[加载指标模板]
    E -->|symptom| G[加载症状模板]
    E -->|time_decay| H[跳过 LLM]

    F --> I[LLM 生成代码]
    G --> I
    I --> J{代码有效？}
    J -->|是 | K[沙箱执行]
    J -->|否 | L[重试/跳过]

    K --> M[应用结果]
    H --> N[时间衰减<br/>TimeDecayExecutor]
    M --> N
    N --> D

    D -->|完成 | O[返回更新后的图]
```

### 组件依赖

```mermaid
graph TD
    UA[UpdateAgent] --> LLM[LangChain LLM]
    UA --> DB[SQLAlchemy DB Session]
    UA --> EG[EntityGraph]

    UA --> NodeType[NodeTypeMatcher]
    UA --> MetricCRUD[MetricCRUD]
    UA --> PatientCRUD[PatientCRUD]

    UA --> Prompts[提示模板]
    Prompts --> MetricPrompt[update_agent_metric.txt]
    Prompts --> SymptomPrompt[update_agent_symptom.txt]

    UA --> Sandbox[沙箱执行环境]
    Sandbox --> ResultApplier[结果应用器]

    TD[TimeDecayExecutor] -.-> UA

    style UA fill:#fff9c4,stroke:#f57f17,stroke-width:2px
    style LLM fill:#e1f5ff,stroke:#01579b
    style DB fill:#c8e6c9,stroke:#2e7d32
```


## 下周计划 (第 9 周)

- [ ] 警告机制的实现
	- [ ] 人为输入
- [ ] report到其他机制的储存
	- [ ] report -> medicine
	- [ ] report -> alarm
- [ ] 角色区分：医生，病人，管理员

可以优化的点
- [x] 节点匹配使用BM25/embedding进行优化
- [x] update agent流程修正，加个code执行结果LLM检查的这一步
- [x] 信息保存改用Langchain 已有的checkpointer 持久化