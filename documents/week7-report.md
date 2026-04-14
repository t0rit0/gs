## 📋 执行摘要

## 已完成任务

### 1. 数据库基础 ✅

#### 1.1 健康指标表结构

```sql
CREATE TABLE health_metric_records (
    record_id VARCHAR(36) PRIMARY KEY,
    patient_id VARCHAR(36) NOT NULL,
    metric_name VARCHAR(100) NOT NULL,
    metric_category VARCHAR(50),

    -- 灵活的值存储
    value_numeric FLOAT,
    value_string VARCHAR(200),
    component_1_name VARCHAR(50),
    component_1_value FLOAT,
    component_2_name VARCHAR(50),
    component_2_value FLOAT,

    unit VARCHAR(20),
    source VARCHAR(50),
    measured_at TIMESTAMP NOT NULL,
    created_at TIMESTAMP DEFAULT NOW()
);
```

**关键设计决策**:
- **复合值**: 血压存储为独立的收缩压/舒张压组件
- **多值类型**: 支持数值、字符串和 JSON 值
- **索引查询**: 针对患者 + 指标 + 时间范围查询优化

#### 1.2 用药管理表结构

```sql
CREATE TABLE medication_cards (
    card_id VARCHAR(36) PRIMARY KEY,
    patient_id VARCHAR(36) NOT NULL,
    doctor_id VARCHAR(36),
    
    -- 药品信息
    drug_name VARCHAR(200) NOT NULL,
    generic_name VARCHAR(200),
    
    -- SIG - 用药说明 (JSON)
    sig JSON NOT NULL,
    -- {"dose": 0.5, "dose_unit": "g", "route": "口服", "frequency": "一天三次", "duration_days": 5}
    
    -- 配药信息
    dispense JSON,
    -- {"total_quantity": 2, "quantity_unit": "盒"}
    
    instructions VARCHAR(500),
    
    -- 时间信息
    prescribed_date DATE NOT NULL,
    start_date DATE,
    end_date DATE,
    
    -- 状态
    status VARCHAR(20) DEFAULT 'active',
    -- active, completed, discontinued, paused, pending
    
    source VARCHAR(20) DEFAULT 'manual',
    -- manual, ai_recommended, ai_generated, patient_self_reported, csv_import
    
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE medication_schedules (
    schedule_id VARCHAR(36) PRIMARY KEY,
    patient_id VARCHAR(36) NOT NULL,
    card_id VARCHAR(36) NOT NULL,
    
    scheduled_date DATE NOT NULL,
    scheduled_time TIME NOT NULL,
    
    -- 从卡片继承 (去规范化便于查询)
    dose FLOAT,
    dose_unit VARCHAR(20),
    route VARCHAR(50),
    
    -- 实际服药信息
    taken_at TIMESTAMP,
    status VARCHAR(20) DEFAULT 'pending',
    -- pending, completed, missed, skipped
    
    notes VARCHAR(500),
    created_at TIMESTAMP DEFAULT NOW()
);
```

**关键设计决策**:
- **SIG 标准格式**: 采用医疗行业标准的 SIG 用药说明格式
- **计划与记录合一**: `medication_schedules` 同时承担计划表和历史记录角色
- **自动计算结束日期**: 从处方日期和疗程天数自动计算
- **状态管理**: 支持 active、completed、discontinued、paused、pending

---

### 2. 后端服务 ✅

#### 2.1 健康指标 CRUD (`backend/database/crud.py`)

```python
class MetricCRUD:
    - create_record()      # 创建并自动解析
    - get_records()        # 带过滤器查询
    - get_latest_record()  # 获取最新记录
```

#### 2.2 趋势分析服务 (`backend/services/trend_analysis_service.py`)

```python
class TrendAnalysisService:
    - analyze_trend()      # 线性回归趋势检测
    - _calculate_statistics()  # 平均值、最小值、最大值、标准差
    - _calculate_trend()   # 方向和斜率
```

**趋势检测算法**:
- **斜率 > 0.01**: 上升趋势
- **斜率 < -0.01**: 下降趋势
- **否则**: 稳定趋势

#### 2.3 用药卡片服务 (`backend/services/medication_card_service.py`)

```python
class MedicationCardService:
    - create_card()        # 创建用药卡片
    - get_patient_cards()  # 获取患者用药列表
    - update_card()        # 更新用药信息
    - complete_card()      # 标记完成疗程
    - discontinue_card()   # 停药
    - import_cards_from_csv()  # CSV 批量导入
    - export_cards_to_csv()    # CSV 批量导出
```

**核心功能**:
- **自动计算结束日期**: 从疗程天数自动计算
- **状态自动管理**: 根据开始日期自动设置 pending/active 状态
- **自动生成计划**: 创建卡片时自动生成今日用药计划
- **CSV 导入导出**: 支持批量导入导出用药数据

#### 2.4 用药计划服务 (`backend/services/medication_schedule_service.py`)

```python
class MedicationScheduleService:
    - generate_todays_schedules()  # 生成今日用药计划
    - confirm_medication()         # 确认服药
    - get_patient_schedules()      # 获取患者计划
    - get_medication_summary()     # 获取用药统计
```

**核心功能**:
- **每日自动生成**: 为每个 active 状态的用药卡片生成当日计划
- **服药确认**: 记录实际服药时间和备注
- **完成率统计**: 计算服药完成率、漏服次数

---

### 3. API 端点 ✅

#### 3.1 健康指标 API

| 端点 | 方法 | 描述 |
|------|------|------|
| `/api/patients/{id}/metrics` | POST | 创建指标记录 |
| `/api/patients/{id}/metrics` | GET | 带过滤器查询记录 |
| `/api/patients/{id}/metrics/latest/{metric}` | GET | 获取最新记录 |
| `/api/patients/{id}/metrics/trend/{metric}` | GET | 趋势分析 |

**请求/响应示例**:
```json
// POST /api/patients/xxx/metrics
{
  "metric_name": "Blood Pressure",
  "value": "145/92",
  "unit": "mmHg",
  "measured_at": "2026-03-13T10:00:00",
  "source": "manual"
}

// Response
{
  "record_id": "uuid-789",
  "component_1": {"name": "Component 1", "value": 145.0},
  "component_2": {"name": "Component 2", "value": 92.0},
  "value_string": "145/92"
}
```

#### 3.2 用药管理 API

| 端点 | 方法 | 描述 |
|------|------|------|
| `/api/patients/{id}/medications` | POST | 创建用药卡片 |
| `/api/patients/{id}/medications` | GET | 获取用药列表 |
| `/api/patients/{id}/medications/{card_id}` | GET | 获取单个卡片 |
| `/api/patients/{id}/medications/{card_id}` | PUT | 更新用药卡片 |
| `/api/patients/{id}/medications/{card_id}/complete` | POST | 完成疗程 |
| `/api/patients/{id}/medications/{card_id}/discontinue` | POST | 停药 |
| `/api/patients/{id}/medications/import` | POST | CSV 批量导入 |
| `/api/patients/{id}/schedules/today` | GET | 获取今日计划 |
| `/api/patients/{id}/schedules/{schedule_id}/confirm` | POST | 确认服药 |
| `/api/patients/{id}/schedules/history/summary` | GET | 获取用药统计 |

**SIG 格式说明**:
```json
{
  "sig": {
    "dose": 0.5,
    "dose_unit": "g",
    "route": "口服",
    "frequency": "一天三次",
    "duration_days": 5
  },
  "dispense": {
    "total_quantity": 2,
    "quantity_unit": "盒"
  }
}
```

---

### 4. 前端 UI ✅

#### 4.1 长期管理 5 模块架构

```mermaid
graph LR
    subgraph LongTerm["长期管理"]
        direction TB

        A[📊 指标总览] --> B[📝 录入数据]
        B --> C[📥 批量导入]
        C --> D[📈 趋势分析]
        D --> E[📉 时间线]
    end

    style LongTerm fill:#e1f5ff,stroke:#01579b,stroke-width:2px
    style A fill:#c8e6c9,stroke:#2e7d32
    style B fill:#c8e6c9,stroke:#2e7d32
    style C fill:#c8e6c9,stroke:#2e7d32
    style D fill:#c8e6c9,stroke:#2e7d32
    style E fill:#c8e6c9,stroke:#2e7d32
```

#### 4.2 患者管理用药标签页

```mermaid
graph TB
    subgraph PatientPage["患者管理页面"]
        direction TB
        
        Tabs[患者详情页签] --> MedTab[💊 用药管理]
        Tabs --> MetricTab[📊 健康指标]
        
        MedTab --> MedSubTabs[用药管理子标签]
        
        MedSubTabs --> CurrentMeds[当前用药]
        MedSubTabs --> TodayMeds[今日用药]
        MedSubTabs --> MedStats[📊 统计]
        
        CurrentMeds --> CardList[用药卡片列表]
        CurrentMeds --> CreateForm[创建用药卡片]
        CurrentMeds --> ImportCSV[CSV 导入]
        
        TodayMeds --> ScheduleList[今日计划列表]
        TodayMeds --> ConfirmBtn[确认服药]
        
        MedStats --> StatsCards[统计卡片]
        MedStats --> CompletionRate[完成率]
    end

    style PatientPage fill:#e1f5ff,stroke:#01579b,stroke-width:2px
    style MedTab fill:#fff9c4,stroke:#f57f17,stroke-width:2px
    style CurrentMeds fill:#c8e6c9,stroke:#2e7d32
    style TodayMeds fill:#c8e6c9,stroke:#2e7d32
    style MedStats fill:#c8e6c9,stroke:#2e7d32
```

### 数据库模式关系

```mermaid
erDiagram
    PATIENT ||--o{ HEALTH_METRIC_RECORD : "has"
    PATIENT ||--o{ MEDICATION_CARD : "has"
    PATIENT ||--o{ CONVERSATION : "participates in"
    PATIENT ||--o{ MEDICATION_SCHEDULE : "has"
    
    MEDICATION_CARD ||--o{ MEDICATION_SCHEDULE : "generates"
    
    CONVERSATION ||--o{ MESSAGE : "contains"
    CONVERSATION ||--o{ REPORT : "generates"
    CONVERSATION ||--o{ MEDICATION_CARD : "creates"
    
    DOCTOR ||--o{ MEDICATION_CARD : "prescribes"
    
    PATIENT {
        string patient_id PK
        string name
        date date_of_birth
        string gender
        json medical_history
        json medications
    }
    
    HEALTH_METRIC_RECORD {
        string record_id PK
        string patient_id FK
        string metric_name
        string metric_category
        float value_numeric
        string value_string
        float component_1_value
        float component_2_value
        string unit
        string source
        timestamp measured_at
    }
    
    MEDICATION_CARD {
        string card_id PK
        string patient_id FK
        string doctor_id FK
        string drug_name
        json sig
        json dispense
        date prescribed_date
        string status
    }
    
    MEDICATION_SCHEDULE {
        string schedule_id PK
        string patient_id FK
        string card_id FK
        date scheduled_date
        time scheduled_time
        timestamp taken_at
        string status
    }
    
    DOCTOR {
        string doctor_id PK
        string name
        string title
        string department
    }
```

---
## 用药管理架构

### 用药卡片生命周期

```mermaid
stateDiagram-v2
    [*] --> Pending: 创建卡片<br/>(开始日期>今天)
    [*] --> Active: 创建卡片<br/>(开始日期≤今天)
    
    Pending --> Active: 到达开始日期
    
    Active --> Completed: 完成疗程
    Active --> Discontinued: 停药
    Active --> Paused: 暂停用药
    
    Completed --> [*]
    Discontinued --> [*]
    Paused --> Active: 恢复用药
    
    note right of Active
        状态说明:
        - active: 进行中
        - completed: 完成疗程
        - discontinued: 中途停药
        - paused: 暂停
        - pending: 待开始
    end note
```

## 未实现


1. **无可穿戴设备集成**
   - 目前仅支持手动录入
   - API 端点已为未来集成预留

2. **无警报/警告系统**
   - 异常值检测未实现
   - 推迟到第 2 阶段

3. **无 PDF 导出**
   - 报告生成推迟
   - 图表下载功能可用

4. **数据验证有限**
   - 仅基础范围检查
   - 需要临床验证规则

5. **用药计划时间固定**
   - 目前使用固定时间点（8:00, 14:00, 20:00）
   - 未来支持自定义时间

---

## 🔮 未来实现设计
### Update Agent 集成

```mermaid
graph TB
    subgraph Trigger["更新触发器"]
        ConversationStart[对话开始]
        UserMessage[用户消息]
        TimeDecay[时间衰减触发]
    end

    subgraph UpdateAgent["Update Agent"]
        StrategyLoader[加载更新策略]
        QueryExecutor[SQL 查询执行器]
        FunctionExecutor[Python 函数执行器]
        NodeUpdater[节点更新器]
    end

    subgraph EntityGraph["EntityGraph"]
        MetricNodes[健康指标节点]
        MedNodes[用药节点]
        SymptomNodes[症状节点]
        DiagnosisNodes[诊断节点]
    end

    subgraph TimeDecay["时间衰减系统"]
        DecayLoader[加载衰减策略]
        DecayCalculator[计算衰减]
        ConfidenceUpdater[更新置信度]
    end

    ConversationStart --> UpdateAgent
    UserMessage --> UpdateAgent
    TimeDecay --> UpdateAgent

    UpdateAgent --> StrategyLoader
    StrategyLoader --> QueryExecutor
    StrategyLoader --> FunctionExecutor

    QueryExecutor --> NodeUpdater
    FunctionExecutor --> NodeUpdater

    NodeUpdater --> EntityGraph

    EntityGraph --> TimeDecay
    TimeDecay --> DecayLoader
    DecayLoader --> DecayCalculator
    DecayCalculator --> ConfidenceUpdater
    ConfidenceUpdater --> EntityGraph

    style UpdateAgent fill:#fff9c4,stroke:#f57f17,stroke-width:2px
    style EntityGraph fill:#e1f5ff,stroke:#01579b,stroke-width:2px
    style TimeDecay fill:#ffcdd2,stroke:#c62828
```

### 两阶段初始化

```mermaid
sequenceDiagram
    participant CM as ConversationManager
    participant PCB as PatientContextBuilder
    participant UA as UpdateAgent
    participant TD as TimeDecayExecutor
    participant EG as EntityGraph

    CM->>PCB: 初始化对话

    PCB->>PCB: 第 1 阶段：加载数据驱动节点
    Note over PCB: 从数据库加载健康指标<br/>加载当前用药<br/>创建指标和用药节点

    PCB->>UA: 自动更新指标和用药节点
    UA->>UA: 执行更新策略
    UA->>EG: 更新节点值

    PCB->>TD: 应用时间衰减
    TD->>TD: 按节点类型计算衰减
    TD->>EG: 更新置信度分数

    PCB-->>CM: 第 1 阶段完成

    CM->>EG: 启动 DrHyper 工作流
    Note over CM: 第 2 阶段：跳过后台更新<br/>依赖 DrHyper 的_update_graph

    EG->>EG: 正常 DrHyper 操作
    Note over EG: Graph LLM 处理<br/>症状/诊断节点
```

### 节点类型分类

```mermaid
graph TD
    subgraph NodeTypes["节点类型分类"]
        direction TB

        Symptom[症状节点] --> SymptomHandler[Graph LLM]
        SymptomHandler --> SymptomApproval[需要审批：✅]

        Metric[健康指标节点] --> MetricHandler[Update Agent]
        MetricHandler --> MetricApproval[需要审批：❌]

        Med[用药节点] --> MedHandler[Update Agent]
        MedHandler --> MedApproval[需要审批：❌]

        Diagnosis[诊断节点] --> DiagnosisHandler[Graph LLM]
        DiagnosisHandler --> DiagnosisApproval[需要审批：✅]

        History[病史节点] --> HistoryHandler[静态]
        HistoryHandler --> HistoryApproval[需要审批：N/A]
    end

    style Metric fill:#c8e6c9,stroke:#2e7d32,stroke-width:2px
    style Med fill:#c8e6c9,stroke:#2e7d32,stroke-width:2px
    style MetricHandler fill:#c8e6c9,stroke:#2e7d32
    style MedHandler fill:#c8e6c9,stroke:#2e7d32
    style Symptom fill:#fff9c4,stroke:#f57f17
    style Diagnosis fill:#ffcdd2,stroke:#c62828
```


---

## 下周计划 (第 8 周)

### 优先任务

1. **DrHyper 集成** 🤖
   - 将指标注入 EntityGraph 节点
   - 实现 Update Agent 策略
   - 时间衰减集成

2. **性能优化** ⚡
   - 数据库查询优化
   - 图表渲染优化
   - 缓存策略实现

5. **用药管理增强** 💊
   - 药物相互作用检查
   - 用药提醒推送通知
   - 药物依从性报告

