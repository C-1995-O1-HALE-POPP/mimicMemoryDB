# MIMIC-III 与 MIMIC-IV 数据表结构中文分析报告

生成日期：2026-06-09  
分析位置：`/home/zihanxu/zihanxu/mimicMemoryDB`  
数据来源：

- MIMIC-III：`../mimic-iii-clinical-database-1.4`，同时发现 `../mimic-iii` 含同名 v1.4 表文件，本报告按完整目录 `mimic-iii-clinical-database-1.4` 描述。
- MIMIC-IV：`../mimic-iv`，本地包含 `hosp`、`icu`、`ed`、`note` 四个模块。
- 建表/约束参考：`../mimic-code/mimic-iii/buildmimic/postgres`、`../mimic-code/mimic-iv/buildmimic/postgres`、`../mimic-code/mimic-iv-ed/buildmimic/postgres`、`../mimic-code/mimic-iv-note/buildmimic/postgres`。
- 行数来源：MIMIC-III v1.4 校验脚本、MIMIC-IV core v3.1 校验脚本、MIMIC-IV-ED v2.2 校验脚本、MIMIC-IV-Note 校验脚本；`provider`、`ingredientevents`、`d_labitems_min_1` 为本地文件计数。

拆分版报告：

- [MIMIC-III 数据表结构中文报告](mimic_iii_schema_report_zh.md)
- [MIMIC-IV 数据表结构中文报告](mimic_iv_schema_report_zh.md)

## 1. 总体结论

MIMIC-III 是一个以单一 schema 组织的 ICU 临床数据库，核心粒度是患者 `SUBJECT_ID`、住院 `HADM_ID`、ICU stay `ICUSTAY_ID`，几乎所有表都有 `ROW_ID` 作为技术主键。它的事件结构以 ICU 监护、检验、用药、诊断、操作和临床文本为主，其中 `CHARTEVENTS`、`LABEVENTS`、`NOTEEVENTS` 是主要大表。

MIMIC-IV 在结构上更模块化：`hosp` 保存全院住院与医嘱、检验、药房、诊断等数据；`icu` 保存 ICU stay 与 ICU 事件；`ed` 单独保存急诊就诊；`note` 单独保存出院小结和放射报告文本。MIMIC-IV 去掉了 MIMIC-III 普遍存在的 `ROW_ID`，更多使用自然键、组合键和模块内 ID，例如 `subject_id`、`hadm_id`、`stay_id`、`labevent_id`、`poe_id`、`emar_id`、`pharmacy_id`。

两版数据库的共通主线是：

- `subject_id`：患者级标识。
- `hadm_id`：住院级标识，可为空时通常表示事件不一定绑定住院。
- `icustay_id` / `stay_id`：ICU 或 ED 停留级标识；MIMIC-III 使用 `ICUSTAY_ID`，MIMIC-IV ICU 与 ED 都使用 `stay_id`，但二者属于不同模块。
- `itemid`：事件项目字典键；ICU 事件通常连到 ICU `d_items`，实验室事件连到 `d_labitems`。
- 时间列：`admittime`、`dischtime`、`intime`、`outtime`、`charttime`、`storetime`、`starttime`、`endtime` 是构造时间线的关键。

本地数据规模概览：

| 数据集/模块 | 表数量 | 本地大小 | 主要大表 |
|---|---:|---:|---|
| MIMIC-III v1.4 | 26 | 约 6.2GB 压缩 CSV | `CHARTEVENTS`、`NOTEEVENTS`、`LABEVENTS` |
| MIMIC-IV hosp | 23 个本地 CSV，其中 1 个本地辅助表 | 约 45GB | `labevents`、`emar_detail`、`emar`、`poe`、`pharmacy`、`prescriptions` |
| MIMIC-IV icu | 9 | 约 46GB | `chartevents`、`inputevents`、`ingredientevents`、`datetimeevents` |
| MIMIC-IV ed | 6 | 约 704MB | `medrecon`、`vitalsign`、`pyxis`、`diagnosis` |
| MIMIC-IV note | 4 | 约 6.3GB | `discharge`、`radiology`、`radiology_detail` |

## 2. 主体关系图

```mermaid
erDiagram
    PATIENT ||--o{ ADMISSION : subject_id
    ADMISSION ||--o{ ICU_STAY : hadm_id
    ADMISSION ||--o{ TRANSFER : hadm_id
    ADMISSION ||--o{ DIAGNOSIS : hadm_id
    ADMISSION ||--o{ PROCEDURE : hadm_id
    ADMISSION ||--o{ LAB_EVENT : hadm_id
    ADMISSION ||--o{ MICRO_EVENT : hadm_id
    ADMISSION ||--o{ MED_ORDER : hadm_id
    ICU_STAY ||--o{ ICU_CHART_EVENT : stay_or_icustay_id
    ICU_STAY ||--o{ ICU_INPUT_EVENT : stay_or_icustay_id
    ICU_STAY ||--o{ ICU_OUTPUT_EVENT : stay_or_icustay_id
    ICU_ITEM_DICT ||--o{ ICU_CHART_EVENT : itemid
    LAB_ITEM_DICT ||--o{ LAB_EVENT : itemid
    ED_STAY }o--|| PATIENT : subject_id
    ED_STAY }o--o| ADMISSION : hadm_id
    NOTE }o--|| PATIENT : subject_id
    NOTE }o--o| ADMISSION : hadm_id
```

说明：上图使用抽象实体名表达两版数据库的共同逻辑。MIMIC-III 中 ICU stay 键名是 `ICUSTAY_ID`；MIMIC-IV ICU 中是 `stay_id`；MIMIC-IV ED 也有 `stay_id`，但属于 `mimiciv_ed` 模块，不能直接和 ICU `stay_id` 混用。

## 3. MIMIC-III 表结构分析

MIMIC-III v1.4 本地目录包含 26 张表。所有主要事实表都有 `ROW_ID` 技术主键，常用业务连接仍然是 `SUBJECT_ID`、`HADM_ID`、`ICUSTAY_ID`。数据库以 ICU 为中心，但也覆盖住院、诊断、操作、实验室、微生物、处方、DRG、CPT 和临床文本。

### 3.1 MIMIC-III 核心实体

- `PATIENTS`：患者人口学和死亡信息。`SUBJECT_ID` 是患者级业务键，建表脚本中 `ROW_ID` 是主键，并对 `SUBJECT_ID` 建唯一约束。
- `ADMISSIONS`：住院记录。`HADM_ID` 是住院级业务键，`SUBJECT_ID` 连接患者。
- `ICUSTAYS`：ICU 停留。`ICUSTAY_ID` 是 ICU stay 业务键，连接 `SUBJECT_ID` 和 `HADM_ID`。
- `TRANSFERS`：病区/护理单元转运，连接住院和 ICU stay。
- `SERVICES`：住院服务科室变更。
- `CALLOUT`：ICU 转出/床位请求流程。

### 3.2 MIMIC-III 事件与字典

- ICU 事件：`CHARTEVENTS`、`DATETIMEEVENTS`、`INPUTEVENTS_CV`、`INPUTEVENTS_MV`、`OUTPUTEVENTS`、`PROCEDUREEVENTS_MV`。
- 医疗编码：`DIAGNOSES_ICD`、`PROCEDURES_ICD`、`CPTEVENTS`、`DRGCODES`。
- 实验室/微生物：`LABEVENTS`、`MICROBIOLOGYEVENTS`。
- 药物：`PRESCRIPTIONS`、`INPUTEVENTS_CV`、`INPUTEVENTS_MV`。
- 临床文本：`NOTEEVENTS`，文本类型由 `CATEGORY`、`DESCRIPTION` 区分。
- 字典：`D_ITEMS`、`D_LABITEMS`、`D_ICD_DIAGNOSES`、`D_ICD_PROCEDURES`、`D_CPT`、`CAREGIVERS`。

### 3.3 MIMIC-III 结构特点

1. `CHARTEVENTS` 极大，官方 PostgreSQL 脚本按 `itemid` 做分区，并为每个分区建立 `itemid` 索引。
2. `INPUTEVENTS_CV` 与 `INPUTEVENTS_MV` 分开，分别对应 CareVue 和 MetaVision 两套 ICU 系统来源；这在 MIMIC-IV 中被统一为 `inputevents`，并额外拆出 `ingredientevents`。
3. 诊断和操作编码为 ICD-9：`DIAGNOSES_ICD.icd9_code`、`PROCEDURES_ICD.icd9_code`。
4. 年龄相关字段在 `PATIENTS.dob`、`ADMISSIONS.admittime` 等时间戳中计算；高龄患者按脱敏规则处理，需要谨慎解释。
5. 临床文本集中在 `NOTEEVENTS`，不像 MIMIC-IV Note 那样拆成出院小结和放射报告独立模块。

### 3.4 MIMIC-III 表目录

| 表 | 行数 | 主键/重要键 | 作用 |
|---|---:|---|---|
| `ADMISSIONS` | 58,976 | PK `ROW_ID`，unique `HADM_ID` | 住院记录、入出院时间、入院类型、保险、语言、婚姻、种族/族裔、院内死亡标志 |
| `CALLOUT` | 34,499 | PK `ROW_ID` | ICU 转出/呼叫床位流程 |
| `CAREGIVERS` | 7,567 | PK `ROW_ID`，unique `CGID` | 护理人员/记录人员字典 |
| `CHARTEVENTS` | 330,712,483 | PK `ROW_ID` | ICU charted observations，连接 `ITEMID`、`CGID`、`ICUSTAY_ID` |
| `CPTEVENTS` | 573,146 | PK `ROW_ID` | CPT 收费/操作事件 |
| `DATETIMEEVENTS` | 4,485,937 | PK `ROW_ID` | ICU 中值为日期时间的事件 |
| `DIAGNOSES_ICD` | 651,047 | PK `ROW_ID` | ICD-9 诊断编码 |
| `DRGCODES` | 125,557 | PK `ROW_ID` | DRG 分组编码 |
| `D_CPT` | 134 | PK `ROW_ID` | CPT 代码分段字典 |
| `D_ICD_DIAGNOSES` | 14,567 | PK `ROW_ID` | ICD-9 诊断字典 |
| `D_ICD_PROCEDURES` | 3,882 | PK `ROW_ID` | ICD-9 操作字典 |
| `D_ITEMS` | 12,487 | PK `ROW_ID`，unique `ITEMID` | ICU 项目字典 |
| `D_LABITEMS` | 753 | PK `ROW_ID`，unique `ITEMID` | 实验室项目字典 |
| `ICUSTAYS` | 61,532 | PK `ROW_ID`，unique `ICUSTAY_ID` | ICU stay 记录 |
| `INPUTEVENTS_CV` | 17,527,935 | PK `ROW_ID` | CareVue 输入/输注事件 |
| `INPUTEVENTS_MV` | 3,618,991 | PK `ROW_ID` | MetaVision 输入/输注事件 |
| `LABEVENTS` | 27,854,055 | PK `ROW_ID` | 实验室检查结果 |
| `MICROBIOLOGYEVENTS` | 631,726 | PK `ROW_ID` | 微生物培养、病原体、抗生素敏感性 |
| `NOTEEVENTS` | 2,083,180 | PK `ROW_ID` | 临床文本记录 |
| `OUTPUTEVENTS` | 4,349,218 | PK `ROW_ID` | ICU 输出量，如尿量、引流量 |
| `PATIENTS` | 46,520 | PK `ROW_ID`，unique `SUBJECT_ID` | 患者人口学与死亡日期 |
| `PRESCRIPTIONS` | 4,156,450 | PK `ROW_ID` | 住院处方 |
| `PROCEDUREEVENTS_MV` | 258,066 | PK `ROW_ID` | MetaVision ICU 操作事件 |
| `PROCEDURES_ICD` | 240,095 | PK `ROW_ID` | ICD-9 操作编码 |
| `SERVICES` | 73,343 | PK `ROW_ID` | 服务科室变更 |
| `TRANSFERS` | 261,897 | PK `ROW_ID` | 院内转运/病区变更 |

### 3.5 MIMIC-III 字段目录

以下字段按本地建表脚本抽取，字段名统一小写展示。

- `admissions`：`row_id`, `subject_id`, `hadm_id`, `admittime`, `dischtime`, `deathtime`, `admission_type`, `admission_location`, `discharge_location`, `insurance`, `language`, `religion`, `marital_status`, `ethnicity`, `edregtime`, `edouttime`, `diagnosis`, `hospital_expire_flag`, `has_chartevents_data`
- `callout`：`row_id`, `subject_id`, `hadm_id`, `submit_wardid`, `submit_careunit`, `curr_wardid`, `curr_careunit`, `callout_wardid`, `callout_service`, `request_tele`, `request_resp`, `request_cdiff`, `request_mrsa`, `request_vre`, `callout_status`, `callout_outcome`, `discharge_wardid`, `acknowledge_status`, `createtime`, `updatetime`, `acknowledgetime`, `outcometime`, `firstreservationtime`, `currentreservationtime`
- `caregivers`：`row_id`, `cgid`, `label`, `description`
- `chartevents`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `itemid`, `charttime`, `storetime`, `cgid`, `value`, `valuenum`, `valueuom`, `warning`, `error`, `resultstatus`, `stopped`
- `cptevents`：`row_id`, `subject_id`, `hadm_id`, `costcenter`, `chartdate`, `cpt_cd`, `cpt_number`, `cpt_suffix`, `ticket_id_seq`, `sectionheader`, `subsectionheader`, `description`
- `datetimeevents`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `itemid`, `charttime`, `storetime`, `cgid`, `value`, `valueuom`, `warning`, `error`, `resultstatus`, `stopped`
- `diagnoses_icd`：`row_id`, `subject_id`, `hadm_id`, `seq_num`, `icd9_code`
- `drgcodes`：`row_id`, `subject_id`, `hadm_id`, `drg_type`, `drg_code`, `description`, `drg_severity`, `drg_mortality`
- `d_cpt`：`row_id`, `category`, `sectionrange`, `sectionheader`, `subsectionrange`, `subsectionheader`, `codesuffix`, `mincodeinsubsection`, `maxcodeinsubsection`
- `d_icd_diagnoses`：`row_id`, `icd9_code`, `short_title`, `long_title`
- `d_icd_procedures`：`row_id`, `icd9_code`, `short_title`, `long_title`
- `d_items`：`row_id`, `itemid`, `label`, `abbreviation`, `dbsource`, `linksto`, `category`, `unitname`, `param_type`, `conceptid`
- `d_labitems`：`row_id`, `itemid`, `label`, `fluid`, `category`, `loinc_code`
- `icustays`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `dbsource`, `first_careunit`, `last_careunit`, `first_wardid`, `last_wardid`, `intime`, `outtime`, `los`
- `inputevents_cv`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `charttime`, `itemid`, `amount`, `amountuom`, `rate`, `rateuom`, `storetime`, `cgid`, `orderid`, `linkorderid`, `stopped`, `newbottle`, `originalamount`, `originalamountuom`, `originalroute`, `originalrate`, `originalrateuom`, `originalsite`
- `inputevents_mv`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `starttime`, `endtime`, `itemid`, `amount`, `amountuom`, `rate`, `rateuom`, `storetime`, `cgid`, `orderid`, `linkorderid`, `ordercategoryname`, `secondaryordercategoryname`, `ordercomponenttypedescription`, `ordercategorydescription`, `patientweight`, `totalamount`, `totalamountuom`, `isopenbag`, `continueinnextdept`, `cancelreason`, `statusdescription`, `comments_editedby`, `comments_canceledby`, `comments_date`, `originalamount`, `originalrate`
- `labevents`：`row_id`, `subject_id`, `hadm_id`, `itemid`, `charttime`, `value`, `valuenum`, `valueuom`, `flag`
- `microbiologyevents`：`row_id`, `subject_id`, `hadm_id`, `chartdate`, `charttime`, `spec_itemid`, `spec_type_desc`, `org_itemid`, `org_name`, `isolate_num`, `ab_itemid`, `ab_name`, `dilution_text`, `dilution_comparison`, `dilution_value`, `interpretation`
- `noteevents`：`row_id`, `subject_id`, `hadm_id`, `chartdate`, `charttime`, `storetime`, `category`, `description`, `cgid`, `iserror`, `text`
- `outputevents`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `charttime`, `itemid`, `value`, `valueuom`, `storetime`, `cgid`, `stopped`, `newbottle`, `iserror`
- `patients`：`row_id`, `subject_id`, `gender`, `dob`, `dod`, `dod_hosp`, `dod_ssn`, `expire_flag`
- `prescriptions`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `startdate`, `enddate`, `drug_type`, `drug`, `drug_name_poe`, `drug_name_generic`, `formulary_drug_cd`, `gsn`, `ndc`, `prod_strength`, `dose_val_rx`, `dose_unit_rx`, `form_val_disp`, `form_unit_disp`, `route`
- `procedureevents_mv`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `starttime`, `endtime`, `itemid`, `value`, `valueuom`, `location`, `locationcategory`, `storetime`, `cgid`, `orderid`, `linkorderid`, `ordercategoryname`, `secondaryordercategoryname`, `ordercategorydescription`, `isopenbag`, `continueinnextdept`, `cancelreason`, `statusdescription`, `comments_editedby`, `comments_canceledby`, `comments_date`
- `procedures_icd`：`row_id`, `subject_id`, `hadm_id`, `seq_num`, `icd9_code`
- `services`：`row_id`, `subject_id`, `hadm_id`, `transfertime`, `prev_service`, `curr_service`
- `transfers`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `dbsource`, `eventtype`, `prev_careunit`, `curr_careunit`, `prev_wardid`, `curr_wardid`, `intime`, `outtime`, `los`

## 4. MIMIC-IV 表结构分析

MIMIC-IV 本地数据按模块组织。核心版本校验脚本指向 MIMIC-IV v3.1；ED 校验脚本标注为 MIMIC-IV-ED v2.2；Note 模块独立。相比 MIMIC-III，MIMIC-IV 最大的结构变化是模块化、去 `ROW_ID`、用 ICD 版本字段支持 ICD-9/ICD-10，并显著扩展医嘱、给药、药房链路。

### 4.1 MIMIC-IV hosp 模块

`hosp` 是住院级主模块，包含患者、住院、转运、诊断、操作、检验、微生物、药房、医嘱、eMAR、DRG、HCPCS、服务科室、门诊测量等。

关键表：

- `patients`：患者级人口学，使用 `anchor_age`、`anchor_year`、`anchor_year_group` 表达脱敏后的年龄/年份锚点。
- `admissions`：住院级主表，`hadm_id` 是主键。
- `transfers`：院内流转，`transfer_id` 是主键。
- `diagnoses_icd` / `procedures_icd`：诊断和操作，含 `icd_code` 与 `icd_version`，可连接对应字典。
- `labevents`：实验室结果，`labevent_id` 是主键。
- `microbiologyevents`：微生物事件，`microevent_id` 是主键。
- `poe` / `poe_detail`：医嘱和医嘱明细。
- `pharmacy` / `prescriptions` / `emar` / `emar_detail`：药房、处方、给药记录和给药明细。
- `omr`：门诊测量或结果记录。
- `provider`：提供者 ID 字典；本地有 42,244 行，但核心校验脚本未列行数。

### 4.2 MIMIC-IV icu 模块

`icu` 模块以 `stay_id` 作为 ICU stay 键。它和 `hosp` 的连接通常通过 `subject_id`、`hadm_id`，以及 `icustays.stay_id`。

关键表：

- `icustays`：ICU stay 主表，`stay_id` 是主键。
- `chartevents`：ICU 监测/记录大表，4.33 亿行，无官方主键约束；实际查询常按 `stay_id`、`itemid`、`charttime`。
- `inputevents`：输入/输注事件，主键为 `orderid, itemid`。
- `ingredientevents`：输入事件成分级明细，本地有 14,253,480 行；建表脚本包含表结构，但核心行数校验脚本未列该表。
- `outputevents`：输出量，主键为 `stay_id, charttime, itemid`。
- `procedureevents`：ICU 操作事件，主键为 `orderid`。
- `datetimeevents`：值为时间戳的 ICU 事件，主键为 `stay_id, itemid, charttime`。
- `d_items`：ICU 项目字典。
- `caregiver`：护理/记录人员 ID。

### 4.3 MIMIC-IV ED 模块

ED 模块独立描述急诊就诊，以 `stay_id` 作为急诊停留键。`edstays.hadm_id` 可为空：未住院或无法映射住院时，只能通过 `subject_id` 和 ED `stay_id` 分析。

表包括：

- `edstays`：急诊 stay 主表，含到达/离开时间、到达方式、结局。
- `triage`：分诊生命体征、疼痛、急诊严重度、主诉。
- `vitalsign`：急诊期间连续/多次生命体征。
- `diagnosis`：ED 诊断，含 ICD 版本。
- `medrecon`：用药核对。
- `pyxis`：急诊药柜/取药记录。

### 4.4 MIMIC-IV Note 模块

Note 模块将文本从核心表中分离出来，本地包含：

- `discharge`：出院小结文本。
- `discharge_detail`：出院小结结构化字段拆分。
- `radiology`：放射报告文本。
- `radiology_detail`：放射报告结构化字段拆分。

Note 表没有在本地 PostgreSQL 脚本中声明外键，但逻辑上可通过 `subject_id`、`hadm_id` 连接 `hosp.patients` 和 `hosp.admissions`；`radiology.hadm_id` 可为空。

## 5. MIMIC-IV 表目录

### 5.1 hosp 与 icu

| 模块 | 表 | 行数 | 主键/重要键 | 作用 |
|---|---|---:|---|---|
| hosp | `admissions` | 546,028 | PK `hadm_id` | 住院记录 |
| hosp | `patients` | 364,627 | PK `subject_id` | 患者人口学与死亡日期 |
| hosp | `transfers` | 2,413,581 | PK `transfer_id` | 院内转运 |
| hosp | `diagnoses_icd` | 6,364,488 | PK `hadm_id, seq_num, icd_code, icd_version` | 诊断编码 |
| hosp | `procedures_icd` | 859,655 | PK `hadm_id, seq_num, icd_code, icd_version` | 操作编码 |
| hosp | `d_icd_diagnoses` | 112,107 | PK `icd_code, icd_version` | 诊断字典 |
| hosp | `d_icd_procedures` | 86,423 | PK `icd_code, icd_version` | 操作字典 |
| hosp | `d_labitems` | 1,650 | PK `itemid` | 实验室项目字典 |
| hosp | `d_labitems_min_1` | 976 | 本地辅助表 | 本地出现的实验室项目频次辅助表，不在官方核心 DDL/校验内 |
| hosp | `labevents` | 158,374,764 | PK `labevent_id` | 实验室结果 |
| hosp | `microbiologyevents` | 3,988,224 | PK `microevent_id` | 微生物结果 |
| hosp | `drgcodes` | 761,856 | 无显式 PK | DRG 编码 |
| hosp | `d_hcpcs` | 89,208 | PK `code` | HCPCS 字典 |
| hosp | `hcpcsevents` | 186,074 | PK `hadm_id, hcpcs_cd, seq_num` | HCPCS 事件 |
| hosp | `services` | 593,071 | PK `hadm_id, transfertime, curr_service` | 服务科室变更 |
| hosp | `omr` | 7,753,027 | 无显式 PK | 门诊/测量结果 |
| hosp | `provider` | 42,244 | 单字段 `provider_id` | 医疗提供者 ID |
| hosp | `poe` | 52,212,109 | PK `poe_id` | 医嘱 |
| hosp | `poe_detail` | 8,504,982 | PK `poe_id, field_name` | 医嘱明细 |
| hosp | `pharmacy` | 17,847,567 | PK `pharmacy_id` | 药房订单 |
| hosp | `prescriptions` | 20,292,611 | PK `pharmacy_id, drug_type, drug` | 处方 |
| hosp | `emar` | 42,808,593 | PK `emar_id` | 电子给药记录 |
| hosp | `emar_detail` | 87,371,064 | 无显式 PK | 给药明细 |
| icu | `icustays` | 94,458 | PK `stay_id` | ICU stay |
| icu | `d_items` | 4,095 | PK `itemid` | ICU 项目字典 |
| icu | `caregiver` | 未列入校验 | `caregiver_id` | ICU 记录人员 ID |
| icu | `chartevents` | 432,997,491 | 无显式 PK | ICU 观察/监护事件 |
| icu | `datetimeevents` | 9,979,761 | PK `stay_id, itemid, charttime` | ICU 时间型事件 |
| icu | `inputevents` | 10,953,713 | PK `orderid, itemid` | ICU 输入/输注 |
| icu | `ingredientevents` | 14,253,480 | 本地计数 | ICU 输入成分明细 |
| icu | `outputevents` | 5,359,395 | PK `stay_id, charttime, itemid` | ICU 输出量 |
| icu | `procedureevents` | 808,706 | PK `orderid` | ICU 操作事件 |

### 5.2 ED 与 Note

| 模块 | 表 | 行数 | 作用 |
|---|---|---:|---|
| ed | `edstays` | 425,087 | 急诊 stay 主表 |
| ed | `triage` | 425,087 | 分诊信息 |
| ed | `vitalsign` | 1,564,610 | 急诊生命体征 |
| ed | `diagnosis` | 899,050 | 急诊诊断 |
| ed | `medrecon` | 2,987,342 | 用药核对 |
| ed | `pyxis` | 1,586,053 | 急诊药柜/给药相关记录 |
| note | `discharge` | 331,793 | 出院小结文本 |
| note | `discharge_detail` | 186,138 | 出院小结结构化字段 |
| note | `radiology` | 2,321,355 | 放射报告文本 |
| note | `radiology_detail` | 6,046,121 | 放射报告结构化字段 |

## 6. MIMIC-IV 字段目录

### 6.1 hosp 字段

- `admissions`：`subject_id`, `hadm_id`, `admittime`, `dischtime`, `deathtime`, `admission_type`, `admit_provider_id`, `admission_location`, `discharge_location`, `insurance`, `language`, `marital_status`, `race`, `edregtime`, `edouttime`, `hospital_expire_flag`
- `patients`：`subject_id`, `gender`, `anchor_age`, `anchor_year`, `anchor_year_group`, `dod`
- `transfers`：`subject_id`, `hadm_id`, `transfer_id`, `eventtype`, `careunit`, `intime`, `outtime`
- `diagnoses_icd`：`subject_id`, `hadm_id`, `seq_num`, `icd_code`, `icd_version`
- `procedures_icd`：`subject_id`, `hadm_id`, `seq_num`, `chartdate`, `icd_code`, `icd_version`
- `d_icd_diagnoses`：`icd_code`, `icd_version`, `long_title`
- `d_icd_procedures`：`icd_code`, `icd_version`, `long_title`
- `d_labitems`：`itemid`, `label`, `fluid`, `category`
- `d_labitems_min_1`：`itemid`, `label`, `fluid`, `category`, `count`
- `labevents`：`labevent_id`, `subject_id`, `hadm_id`, `specimen_id`, `itemid`, `order_provider_id`, `charttime`, `storetime`, `value`, `valuenum`, `valueuom`, `ref_range_lower`, `ref_range_upper`, `flag`, `priority`, `comments`
- `microbiologyevents`：`microevent_id`, `subject_id`, `hadm_id`, `micro_specimen_id`, `order_provider_id`, `chartdate`, `charttime`, `spec_itemid`, `spec_type_desc`, `test_seq`, `storedate`, `storetime`, `test_itemid`, `test_name`, `org_itemid`, `org_name`, `isolate_num`, `quantity`, `ab_itemid`, `ab_name`, `dilution_text`, `dilution_comparison`, `dilution_value`, `interpretation`, `comments`
- `drgcodes`：`subject_id`, `hadm_id`, `drg_type`, `drg_code`, `description`, `drg_severity`, `drg_mortality`
- `d_hcpcs`：`code`, `category`, `long_description`, `short_description`
- `hcpcsevents`：`subject_id`, `hadm_id`, `chartdate`, `hcpcs_cd`, `seq_num`, `short_description`
- `services`：`subject_id`, `hadm_id`, `transfertime`, `prev_service`, `curr_service`
- `omr`：`subject_id`, `chartdate`, `seq_num`, `result_name`, `result_value`
- `provider`：`provider_id`
- `poe`：`poe_id`, `poe_seq`, `subject_id`, `hadm_id`, `ordertime`, `order_type`, `order_subtype`, `transaction_type`, `discontinue_of_poe_id`, `discontinued_by_poe_id`, `order_provider_id`, `order_status`
- `poe_detail`：`poe_id`, `poe_seq`, `subject_id`, `field_name`, `field_value`
- `pharmacy`：`subject_id`, `hadm_id`, `pharmacy_id`, `poe_id`, `starttime`, `stoptime`, `medication`, `proc_type`, `status`, `entertime`, `verifiedtime`, `route`, `frequency`, `disp_sched`, `infusion_type`, `sliding_scale`, `lockout_interval`, `basal_rate`, `one_hr_max`, `doses_per_24_hrs`, `duration`, `duration_interval`, `expiration_value`, `expiration_unit`, `expirationdate`, `dispensation`, `fill_quantity`
- `prescriptions`：`subject_id`, `hadm_id`, `pharmacy_id`, `poe_id`, `poe_seq`, `order_provider_id`, `starttime`, `stoptime`, `drug_type`, `drug`, `formulary_drug_cd`, `gsn`, `ndc`, `prod_strength`, `form_rx`, `dose_val_rx`, `dose_unit_rx`, `form_val_disp`, `form_unit_disp`, `doses_per_24_hrs`, `route`
- `emar`：`subject_id`, `hadm_id`, `emar_id`, `emar_seq`, `poe_id`, `pharmacy_id`, `enter_provider_id`, `charttime`, `medication`, `event_txt`, `scheduletime`, `storetime`
- `emar_detail`：`subject_id`, `emar_id`, `emar_seq`, `parent_field_ordinal`, `administration_type`, `pharmacy_id`, `barcode_type`, `reason_for_no_barcode`, `complete_dose_not_given`, `dose_due`, `dose_due_unit`, `dose_given`, `dose_given_unit`, `will_remainder_of_dose_be_given`, `product_amount_given`, `product_unit`, `product_code`, `product_description`, `product_description_other`, `prior_infusion_rate`, `infusion_rate`, `infusion_rate_adjustment`, `infusion_rate_adjustment_amount`, `infusion_rate_unit`, `route`, `infusion_complete`, `completion_interval`, `new_iv_bag_hung`, `continued_infusion_in_other_location`, `restart_interval`, `side`, `site`, `non_formulary_visual_verification`

### 6.2 icu 字段

- `icustays`：`subject_id`, `hadm_id`, `stay_id`, `first_careunit`, `last_careunit`, `intime`, `outtime`, `los`
- `d_items`：`itemid`, `label`, `abbreviation`, `linksto`, `category`, `unitname`, `param_type`, `lownormalvalue`, `highnormalvalue`
- `caregiver`：`caregiver_id`
- `chartevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `charttime`, `storetime`, `itemid`, `value`, `valuenum`, `valueuom`, `warning`
- `datetimeevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `charttime`, `storetime`, `itemid`, `value`, `valueuom`, `warning`
- `inputevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `starttime`, `endtime`, `storetime`, `itemid`, `amount`, `amountuom`, `rate`, `rateuom`, `orderid`, `linkorderid`, `ordercategoryname`, `secondaryordercategoryname`, `ordercomponenttypedescription`, `ordercategorydescription`, `patientweight`, `totalamount`, `totalamountuom`, `isopenbag`, `continueinnextdept`, `statusdescription`, `originalamount`, `originalrate`
- `ingredientevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `starttime`, `endtime`, `storetime`, `itemid`, `amount`, `amountuom`, `rate`, `rateuom`, `orderid`, `linkorderid`, `statusdescription`, `originalamount`, `originalrate`
- `outputevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `charttime`, `storetime`, `itemid`, `value`, `valueuom`
- `procedureevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `starttime`, `endtime`, `storetime`, `itemid`, `value`, `valueuom`, `location`, `locationcategory`, `orderid`, `linkorderid`, `ordercategoryname`, `ordercategorydescription`, `patientweight`, `isopenbag`, `continueinnextdept`, `statusdescription`, `originalamount`, `originalrate`

### 6.3 ED 字段

- `edstays`：`subject_id`, `hadm_id`, `stay_id`, `intime`, `outtime`, `gender`, `race`, `arrival_transport`, `disposition`
- `triage`：`subject_id`, `stay_id`, `temperature`, `heartrate`, `resprate`, `o2sat`, `sbp`, `dbp`, `pain`, `acuity`, `chiefcomplaint`
- `vitalsign`：`subject_id`, `stay_id`, `charttime`, `temperature`, `heartrate`, `resprate`, `o2sat`, `sbp`, `dbp`, `rhythm`, `pain`
- `diagnosis`：`subject_id`, `stay_id`, `seq_num`, `icd_code`, `icd_version`, `icd_title`
- `medrecon`：`subject_id`, `stay_id`, `charttime`, `name`, `gsn`, `ndc`, `etc_rn`, `etccode`, `etcdescription`
- `pyxis`：`subject_id`, `stay_id`, `charttime`, `med_rn`, `name`, `gsn_rn`, `gsn`

### 6.4 Note 字段

- `discharge`：`note_id`, `subject_id`, `hadm_id`, `note_type`, `note_seq`, `charttime`, `storetime`, `text`
- `discharge_detail`：`note_id`, `subject_id`, `field_name`, `field_value`, `field_ordinal`
- `radiology`：`note_id`, `subject_id`, `hadm_id`, `note_type`, `note_seq`, `charttime`, `storetime`, `text`
- `radiology_detail`：`note_id`, `subject_id`, `field_name`, `field_value`, `field_ordinal`

## 7. 两版数据库的关键差异

### 7.1 组织方式

MIMIC-III 是单 schema，所有表放在一起。MIMIC-IV 是多模块，核心模块进一步分为 `mimiciv_hosp` 与 `mimiciv_icu`，另有 `mimiciv_ed` 和 `mimiciv_note`。因此在 MIMIC-IV 中写 SQL 时最好显式带模块前缀，避免 `stay_id`、`d_items`、`diagnosis` 等名称误用。

### 7.2 主键与标识符

MIMIC-III 普遍有 `ROW_ID`，但分析时通常不应把它当临床业务 ID；它更像导入顺序或技术键。MIMIC-IV 去掉了全局 `row_id`，改用表内自然键或组合键，例如 `labevent_id`、`microevent_id`、`poe_id`、`emar_id`、`pharmacy_id`、`stay_id`。

常见映射：

| MIMIC-III | MIMIC-IV | 说明 |
|---|---|---|
| `SUBJECT_ID` | `subject_id` | 患者级标识，语义一致 |
| `HADM_ID` | `hadm_id` | 住院级标识，语义一致 |
| `ICUSTAY_ID` | `stay_id` in `icu.icustays` | ICU stay 标识；字段名变化 |
| `CGID` | `caregiver_id` | 记录人员/护理人员标识 |
| `ITEMID` | `itemid` | 项目字典键，但 ICU 与 lab 使用不同字典 |
| `ROW_ID` | 多数表无对应字段 | MIMIC-IV 基本去除技术行号 |

### 7.3 编码系统

MIMIC-III 的 `DIAGNOSES_ICD` 和 `PROCEDURES_ICD` 只含 ICD-9 字段 `icd9_code`。MIMIC-IV 使用 `icd_code` 加 `icd_version`，支持 ICD-9 和 ICD-10。因此跨版本映射疾病队列时，不能简单按 code 字符串等值连接，需要处理 ICD 版本和映射表。

### 7.4 药物链路

MIMIC-III 药物相关主要看：

- `PRESCRIPTIONS`
- `INPUTEVENTS_CV`
- `INPUTEVENTS_MV`

MIMIC-IV 把药物链路拆得更细：

- 医嘱：`poe`, `poe_detail`
- 药房订单：`pharmacy`
- 处方：`prescriptions`
- 给药：`emar`, `emar_detail`
- ICU 输注：`inputevents`, `ingredientevents`

因此在 MIMIC-IV 中做药物暴露，建议按研究问题选择链路：处方意图用 `prescriptions`/`pharmacy`，实际给药用 `emar`/`emar_detail`，ICU 连续输注用 `inputevents`/`ingredientevents`。

### 7.5 文本数据

MIMIC-III 使用 `NOTEEVENTS` 一个大表承载多类临床文本，通过 `category`、`description` 区分。MIMIC-IV Note 将文本模块化，当前本地数据主要是 `discharge` 和 `radiology` 两类，细节表则把结构化字段拆成 `field_name`、`field_value`、`field_ordinal`。

### 7.6 急诊数据

MIMIC-III 的急诊信息主要散落在 `ADMISSIONS.edregtime`、`ADMISSIONS.edouttime` 和入院来源等字段中。MIMIC-IV 有独立 ED 模块，能分析急诊 stay、分诊、生命体征、急诊诊断、用药核对和 Pyxis 取药。

## 8. 常用连接路径

### 8.1 MIMIC-III

患者到住院：

```sql
SELECT *
FROM patients p
JOIN admissions a
  ON p.subject_id = a.subject_id;
```

住院到 ICU stay：

```sql
SELECT *
FROM admissions a
JOIN icustays i
  ON a.hadm_id = i.hadm_id;
```

ICU stay 到 chart events：

```sql
SELECT ce.*, di.label
FROM chartevents ce
LEFT JOIN d_items di
  ON ce.itemid = di.itemid
WHERE ce.icustay_id = :icustay_id;
```

住院到实验室：

```sql
SELECT le.*, dl.label, dl.fluid, dl.category
FROM labevents le
LEFT JOIN d_labitems dl
  ON le.itemid = dl.itemid
WHERE le.hadm_id = :hadm_id;
```

### 8.2 MIMIC-IV

患者到住院：

```sql
SELECT *
FROM mimiciv_hosp.patients p
JOIN mimiciv_hosp.admissions a
  ON p.subject_id = a.subject_id;
```

住院到 ICU stay：

```sql
SELECT *
FROM mimiciv_hosp.admissions a
JOIN mimiciv_icu.icustays i
  ON a.hadm_id = i.hadm_id;
```

ICU stay 到 chart events：

```sql
SELECT ce.*, di.label, di.category
FROM mimiciv_icu.chartevents ce
LEFT JOIN mimiciv_icu.d_items di
  ON ce.itemid = di.itemid
WHERE ce.stay_id = :stay_id;
```

住院到医嘱、药房、eMAR：

```sql
SELECT p.subject_id, p.hadm_id, p.poe_id, ph.pharmacy_id, e.emar_id
FROM mimiciv_hosp.poe p
LEFT JOIN mimiciv_hosp.pharmacy ph
  ON p.poe_id = ph.poe_id
LEFT JOIN mimiciv_hosp.emar e
  ON ph.pharmacy_id = e.pharmacy_id
WHERE p.hadm_id = :hadm_id;
```

ED stay 到住院：

```sql
SELECT ed.*, a.admittime, a.dischtime
FROM mimiciv_ed.edstays ed
LEFT JOIN mimiciv_hosp.admissions a
  ON ed.hadm_id = a.hadm_id;
```

Note 到住院：

```sql
SELECT n.note_id, n.subject_id, n.hadm_id, n.charttime, n.text
FROM mimiciv_note.discharge n
JOIN mimiciv_hosp.admissions a
  ON n.hadm_id = a.hadm_id;
```

## 9. 索引与性能建议

官方脚本体现了两版数据库的查询优化重点：

- MIMIC-III：广泛为 `SUBJECT_ID`、`HADM_ID`、`ICUSTAY_ID`、`ITEMID`、`CHARTTIME`、编码字段建立索引；`CHARTEVENTS` 按 `itemid` 分区，并为分区建 `itemid` 索引。
- MIMIC-IV core：主要索引时间列、字典文本列、`poe_id`、`pharmacy_id`、`hadm_id`、`careunit`、`itemid` 相关字段。例如 `labevents(charttime, storetime)`、`chartevents(charttime, storetime)`、`icustays(intime, outtime)`。
- MIMIC-IV ED：索引重点是 `subject_id, stay_id` 和 `charttime`，例如 `vitalsign(subject_id, stay_id, charttime)`。
- MIMIC-IV Note：本地脚本没有单独索引文件；如果要高频查询，建议至少为 `note_id`、`subject_id`、`hadm_id`、`charttime` 建索引，文本检索则考虑全文索引或外部检索系统。

面向本地分析的建议：

1. 不要直接全表扫 `chartevents`、`labevents`、`emar_detail` 这类大表。先建立 cohort，再按 `subject_id`、`hadm_id`、`stay_id`、`itemid`、时间窗口过滤。
2. ICU 时间线建议统一到 stay 级：MIMIC-III 用 `icustay_id`，MIMIC-IV 用 `stay_id`。
3. 住院时间线建议统一到 hadm 级：从 `admissions` 开始，向下连接 diagnoses、procedures、labs、microbiology、medications、notes。
4. 跨版本研究不要依赖字段名完全一致；应先建立中间标准层，例如 `patient`, `admission`, `icu_stay`, `lab_event`, `medication_event`, `diagnosis`, `procedure`, `note`。
5. 药物研究要区分“开立”“药房处理”“实际给药”“ICU 输注”四类语义；MIMIC-IV 的药物链路比 MIMIC-III 更细，直接合并会造成重复或语义混杂。
6. 文本研究要注意 Note 模块与结构化数据不在同一目录；MIMIC-IV `radiology.hadm_id` 可为空，应保留 `subject_id` 连接兜底。

## 10. 迁移/对齐建议

如果要把 MIMIC-III 和 MIMIC-IV 统一进同一个分析或 MemoryDB 层，建议按以下规范抽象：

| 标准层 | MIMIC-III 来源 | MIMIC-IV 来源 | 注意事项 |
|---|---|---|---|
| patient | `PATIENTS` | `hosp.patients` | MIMIC-IV 用 `anchor_age`，MIMIC-III 用 DOB/入院时间推导年龄 |
| admission | `ADMISSIONS` | `hosp.admissions` | 入出院、死亡、入院来源字段名有差异 |
| icu_stay | `ICUSTAYS` | `icu.icustays` | `ICUSTAY_ID` 改为 `stay_id` |
| transfer | `TRANSFERS` | `hosp.transfers` | MIMIC-III 有 `prev_careunit/curr_careunit`，MIMIC-IV 为 `careunit/eventtype` |
| diagnosis | `DIAGNOSES_ICD` | `hosp.diagnoses_icd` | MIMIC-IV 必须保留 `icd_version` |
| procedure | `PROCEDURES_ICD`, `PROCEDUREEVENTS_MV` | `hosp.procedures_icd`, `icu.procedureevents` | 区分编码型操作和 ICU 实际过程事件 |
| lab | `LABEVENTS` | `hosp.labevents` | MIMIC-IV 字段更丰富，有 reference range、priority、comments |
| microbiology | `MICROBIOLOGYEVENTS` | `hosp.microbiologyevents` | MIMIC-IV 增加 test/specimen/provider 等更细字段 |
| chart_event | `CHARTEVENTS` | `icu.chartevents` | 字典均为 `d_items`，但 itemid 体系不可直接等价 |
| input_event | `INPUTEVENTS_CV`, `INPUTEVENTS_MV` | `icu.inputevents`, `icu.ingredientevents` | MIMIC-III 来源系统分裂，MIMIC-IV 有成分明细 |
| output_event | `OUTPUTEVENTS` | `icu.outputevents` | 字段较接近，但键和精度不同 |
| medication | `PRESCRIPTIONS` | `hosp.prescriptions`, `pharmacy`, `emar`, `emar_detail`, `poe` | MIMIC-IV 药物链路更完整 |
| note | `NOTEEVENTS` | `note.discharge`, `note.radiology` | MIMIC-IV 文本类别更窄但模块更清晰 |
| emergency | `ADMISSIONS.edregtime/edouttime` | `ed.*` | MIMIC-IV ED 能支持独立急诊分析 |

## 11. 数据质量与使用风险

- MIMIC 数据是脱敏数据，日期和年龄经过处理；不要把年份当真实日历年解释。
- `hadm_id` 在实验室、微生物、文本、ED、放射等表中可能为空。构造 cohort 时需要决定是否保留这些事件。
- MIMIC-IV `chartevents` 没有显式主键，重复行和同一时间多项记录需要按 `subject_id/hadm_id/stay_id/itemid/charttime/storetime` 等组合判断。
- MIMIC-IV `emar_detail` 没有启用主键约束，且字段非常宽，做药物剂量分析时需要先定义清楚去重和单位标准化规则。
- MIMIC-III `INPUTEVENTS_CV` 与 `INPUTEVENTS_MV` 结构差异大，合并前需要统一时间字段、剂量字段、单位和状态字段。
- 字典 `itemid` 不能跨 MIMIC-III 与 MIMIC-IV 直接等价。即使标签类似，也建议通过官方概念脚本、LOINC/RxNorm/OMOP 映射或人工校验后使用。

## 12. 快速查询入口

如果只想从患者/住院开始探索：

- MIMIC-III：从 `PATIENTS`、`ADMISSIONS`、`ICUSTAYS` 开始。
- MIMIC-IV：从 `hosp.patients`、`hosp.admissions`、`icu.icustays` 开始。

如果要做 ICU 生命体征/监测：

- MIMIC-III：`CHARTEVENTS` + `D_ITEMS`
- MIMIC-IV：`icu.chartevents` + `icu.d_items`

如果要做实验室：

- MIMIC-III：`LABEVENTS` + `D_LABITEMS`
- MIMIC-IV：`hosp.labevents` + `hosp.d_labitems`

如果要做诊断/共病：

- MIMIC-III：`DIAGNOSES_ICD` + `D_ICD_DIAGNOSES`
- MIMIC-IV：`hosp.diagnoses_icd` + `hosp.d_icd_diagnoses`

如果要做文本：

- MIMIC-III：`NOTEEVENTS`
- MIMIC-IV：`note.discharge`、`note.radiology`

如果要做急诊：

- MIMIC-III：只能使用 `ADMISSIONS` 中 ED 时间和入院来源等有限字段。
- MIMIC-IV：使用 `ed.edstays`、`ed.triage`、`ed.vitalsign`、`ed.diagnosis`、`ed.medrecon`、`ed.pyxis`。

## 13. 结语

MIMIC-III 更像一个 ICU 中心、单 schema、以 `ROW_ID` 技术键支撑的大型关系库；MIMIC-IV 则是一个模块化、更接近现代 EHR 数据流的结构化数据库，住院、ICU、急诊和文本被明确拆分。对于后续构建统一 MemoryDB 或队列抽取层，推荐以 `subject_id -> hadm_id -> stay_id -> event_time -> event_type/itemid` 作为主干，把诊断、操作、检验、微生物、用药、文本、急诊分别建成标准事件层，再针对跨版本字段差异做映射。
