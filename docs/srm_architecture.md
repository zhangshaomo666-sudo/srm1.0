# 独立供应商管理系统（SRM）与双系统解耦架构设计

## 一、双系统解耦与 AI 协同架构图（Mermaid）

> **使用提示**：可将下方 Mermaid 代码粘贴至 Typora、Obsidian、GitHub 或 [mermaid.live](https://mermaid.live/) 导出高清 SVG/PNG 用于汇报。

```mermaid
flowchart TB
    %% 样式定义
    classDef client fill:#EBF5FF,stroke:#2563EB,stroke-width:2px,color:#1E3A8A
    classDef ai fill:#F3E8FF,stroke:#7C3AED,stroke-width:2px,color:#4C1D95
    classDef crm fill:#ECFDF5,stroke:#059669,stroke-width:2px,color:#064E3B
    classDef srm fill:#E0F2FE,stroke:#0284C7,stroke-width:2px,color:#0C4A6E
    classDef future fill:#F3F4F6,stroke:#4B5563,stroke-dasharray: 5 5,color:#1F2937

    %% 1. 独立交互层
    subgraph Entry["1. 独立前端与统一 AI 入口"]
        direction LR
        WebCRM["CRM 前端工作台<br/>Vue 3 (:5173)"]:::crm
        AIAssistant["AI 助理对话窗口（零侵入跨系统粘合层）<br/>例：查客户 A 订单 500 套，供应商库存够不够？"]:::ai
        WebSRM["SRM 前端工作台<br/>Vue 3 (:5174)"]:::srm
    end

    %% 2. 双 Skill 适配层
    subgraph SkillLayer["2. 双 Skill 能力层（统一员工工号透传）"]
        direction LR
        SkillCRM["crm-skill<br/>(HTTP CLI → :8000)"]:::ai
        SkillSRM["srm-skill (新增)<br/>(HTTP CLI → :8001 / 含 check-inventory)"]:::ai
    end

    %% 3. 完全独立的双后端服务
    subgraph Services["3. 物理隔离的双后端服务（零代码耦合，端口与库完全独立）"]
        direction LR
        subgraph CRM_Sys["CRM 客户管理系统 (crm1.0 基线不动)"]
            CRM_API["FastAPI (:8000)<br/>RBAC 网关 + 客户/跟进/审计"]:::crm
            CRM_DB[("crm.db (SQLite)<br/>users / customers / followups / audit_logs")]:::crm
            CRM_API --> CRM_DB
        end

        subgraph SRM_Sys["SRM 供应商管理系统 (srm1.0 独立新建)"]
            SRM_API["FastAPI (:8001)<br/>RBAC 网关 + 供应商/供货库存/审计"]:::srm
            SRM_DB[("srm.db (SQLite)<br/>users / suppliers / supplier_items / followups / audit_logs")]:::srm
            SRM_API --> SRM_DB
        end
    end

    %% 4. 未来演进层
    Bridge["V2.0 产供销协同服务（按需扩展）<br/>仅通过标准 REST API + 业务编码 (SUP/SKU) 对接，实现订单锁库与入库回写"]:::future

    %% 跨层连线
    WebCRM -- "HTTP (web)" --> CRM_API
    WebSRM -- "HTTP (web)" --> SRM_API
    AIAssistant --> SkillCRM
    AIAssistant --> SkillSRM
    SkillCRM -- "X-User-Id + ai_skill" --> CRM_API
    SkillSRM -- "X-User-Id + ai_skill" --> SRM_API
    CRM_API -. "未来 API 契约互通" .- Bridge
    SRM_API -. "未来 API 契约互通" .- Bridge
```

---

## 二、2 分钟讲透双系统解耦架构（口语化汇报脚本）

汇报时紧扣 **“物理隔离、契约对齐、AI 粘合、平滑演进”** 四个要点：

1. **物理隔离，零互相影响**：
   * CRM（`:8000` / `:5173`）和 SRM（`:8001` / `:5174`）是两套完全独立的代码库、端口和数据库。开发或升级供应商系统时，绝对不会把已经验收通过的 CRM 改崩。
2. **契约对齐，拒绝数据孤岛**：
   * 虽然两个系统物理独立，但我们在底层约定好了三项轻量契约：统一的员工工号与请求头鉴权协议（`X-User-Id`）、全局唯一的业务编码（`SUP-xxxx` / `SKU-xxxx`）、以及纯 REST HTTP 接口规范。
3. **AI 助理充当“零侵入粘合层”**：
   * 把 `crm-skill` 和 `srm-skill` 同时挂载到 AI 助理后，哪怕两套系统代码一行没连，AI 已经可以在一次对话里先去 CRM 查客户订单，再去 SRM 查对应 SKU 的供应商参考库存与交期，并受各自后端 RBAC 兜底（业务员看不到采购底价）。
4. **平滑演进至 V2.0**：
   * 等两边独立运行稳定，如果未来需要“防超卖锁库”或“采购入库自动改写销售订单状态”，只需在中间新增一个协同服务，通过现成 API 和 SKU 编码把两边串起来即可，无需推倒重写。