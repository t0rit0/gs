# 当前版本
# 本周完成内容
### 前端对接与测试
- [x] 完成前端审查功能的端到端测试
- [x] 修复前后端 API 对接问题
- [x] 完善错误处理和用户提示
- [x] data manager的route以及debug
###  Key Node + 报告增强
- [x] 实现 Key Node 识别机制
  - 五维度评分：中心性、置信度、时序相关性、临床意义、社区角色
  - 百分位阈值识别
- [x] 新节点的连边机制
  - LLM 驱动的语义关联
  - 关键词相似度计算作为降级方案
- [ ] 报告生成集成 Key Node 信息
### 患者数据样本构建
- [ ] 创建示例患者数据
- [ ] 包括节点化的 metric 信息
- [ ] 测试完整诊断流程

## 增量连边功能实现与测试
能概述
实现 DrHyper EntityGraph 的增量连边机制，当新节点加入时自动创建语义关联边。

**相关文件**:

| 文件 | 说明 |
|------|------|
| `drhyper/core/graph.py` | EntityGraph 增量连边核心实现 |
| `tests/unit/test_incremental_edges.py` | 单元测试 (Mock LLM) 
| `tests/integration/test_incremental_edges_integration.py` | 集成测试 (真实 API) |

#### 核心方法

```python
def _create_incremental_edges(
    self,
    new_nodes: List[Dict],
    max_candidates: int = 5
) -> Tuple[List[Dict], List[str]]:
    """
    为新节点创建增量边
    流程:
    1. 选择候选节点 (_select_candidate_nodes)
    2. LLM 分析语义关联
    3. 创建边并去重 (_deduplicate_edges)
    4. 添加到 Relation Graph (_add_incremental_edges_to_graphs)
    """

```
#### 候选节点选择策略

```python
def _select_candidate_nodes(
    self,
    new_node: Dict,
    max_candidates: int = 5
) -> List[str]:
    """
    选择候选节点进行连边
    策略:
    1. update nodes
      2.update nodes neighbors
      3, new nodes
    """
```
# week7 task list
1. **健康指标管理**
   - [ ] 设计health_metric_records表结构
     - 指标类型（血压、血糖、心率等）
     - 测量时间、数值、单位
     - 数据来源（手动、可穿戴设备、定期检查）
   - [ ] 实现指标录入功能
     - 手动录入界面
     - 批量导入（CSV/Excel）
     - 外部API集成（可穿戴设备）
   - [ ] 指标数据处理
     - 数据提取
     - 标准化
     - 数据验证
   - [ ] 指标查询API
     - 按时间范围查询
     - 按指标类型查询
     - 最新指标获取

1. **时间线管理**
   - [ ] 设计时间线事件模型
     - 就诊记录
     - 指标记录
     - 用药变更
     - 诊断变化
   - [ ] 实现时间线数据聚合
     - 从多表聚合事件
     - 按时间排序
   - [ ] 时间线API
     - 获取患者完整时间线
     - 按事件类型过滤

1. **趋势分析与报告**
   - [ ] 趋势分析算法
     - 血压趋势分析
     - 指标变化率计算
     - 异常检测
   - [ ] 报告生成
     - 患者健康报告
     - 指标统计图表
     - PDF导出
   - [ ] 数据可视化

1. **与DrHyper集成**
   - [ ] 指标数据注入对话
     - 将历史指标作为上下文
     - 趋势分析结果提示
   - [ ] 对话记录关联时间线
     - 诊断结论记录到时间线
     - 用药建议记录到时间线