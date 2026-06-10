# MIMIC-III 数据表结构中文报告

生成日期：2026-06-09  
数据位置：`../mimic-iii-clinical-database-1.4`  
参考脚本：`../mimic-code/mimic-iii/buildmimic/postgres`

## 1. 总体定位

MIMIC-III v1.4 是一个以 ICU 为中心的单 schema 临床数据库。本地目录包含 26 张 `.csv.gz` 表，总压缩大小约 6.2GB。它把患者、住院、ICU stay、病区转运、诊断、操作、实验室、微生物、处方、ICU 事件和临床文本放在同一个逻辑库中。

MIMIC-III 的核心粒度是：

- `SUBJECT_ID`：患者。
- `HADM_ID`：一次住院。
- `ICUSTAY_ID`：一次 ICU 停留。
- `ROW_ID`：多数表的技术主键，不建议把它当临床语义 ID。
- `ITEMID`：事件项目字典键，ICU 事件连 `D_ITEMS`，实验室事件连 `D_LABITEMS`。

整体主线可以理解为：

```text
PATIENTS
  -> ADMISSIONS
      -> ICUSTAYS
          -> CHARTEVENTS / INPUTEVENTS_* / OUTPUTEVENTS / DATETIMEEVENTS / PROCEDUREEVENTS_MV
      -> DIAGNOSES_ICD / PROCEDURES_ICD / LABEVENTS / MICROBIOLOGYEVENTS / PRESCRIPTIONS / NOTEEVENTS
```

## 2. MIMIC-III 关系图

```mermaid
erDiagram
    PATIENTS ||--o{ ADMISSIONS : SUBJECT_ID
    PATIENTS ||--o{ ICUSTAYS : SUBJECT_ID
    ADMISSIONS ||--o{ ICUSTAYS : HADM_ID
    ADMISSIONS ||--o{ TRANSFERS : HADM_ID
    ADMISSIONS ||--o{ SERVICES : HADM_ID
    ADMISSIONS ||--o{ CALLOUT : HADM_ID

    ADMISSIONS ||--o{ DIAGNOSES_ICD : HADM_ID
    ADMISSIONS ||--o{ PROCEDURES_ICD : HADM_ID
    ADMISSIONS ||--o{ CPTEVENTS : HADM_ID
    ADMISSIONS ||--o{ DRGCODES : HADM_ID
    ADMISSIONS ||--o{ LABEVENTS : HADM_ID
    ADMISSIONS ||--o{ MICROBIOLOGYEVENTS : HADM_ID
    ADMISSIONS ||--o{ PRESCRIPTIONS : HADM_ID
    ADMISSIONS ||--o{ NOTEEVENTS : HADM_ID

    ICUSTAYS ||--o{ CHARTEVENTS : ICUSTAY_ID
    ICUSTAYS ||--o{ DATETIMEEVENTS : ICUSTAY_ID
    ICUSTAYS ||--o{ INPUTEVENTS_CV : ICUSTAY_ID
    ICUSTAYS ||--o{ INPUTEVENTS_MV : ICUSTAY_ID
    ICUSTAYS ||--o{ OUTPUTEVENTS : ICUSTAY_ID
    ICUSTAYS ||--o{ PROCEDUREEVENTS_MV : ICUSTAY_ID

    D_ITEMS ||--o{ CHARTEVENTS : ITEMID
    D_ITEMS ||--o{ DATETIMEEVENTS : ITEMID
    D_ITEMS ||--o{ INPUTEVENTS_MV : ITEMID
    D_ITEMS ||--o{ OUTPUTEVENTS : ITEMID
    D_ITEMS ||--o{ PROCEDUREEVENTS_MV : ITEMID
    D_LABITEMS ||--o{ LABEVENTS : ITEMID
    D_ICD_DIAGNOSES ||--o{ DIAGNOSES_ICD : ICD9_CODE
    D_ICD_PROCEDURES ||--o{ PROCEDURES_ICD : ICD9_CODE
    CAREGIVERS ||--o{ CHARTEVENTS : CGID
    CAREGIVERS ||--o{ DATETIMEEVENTS : CGID
    CAREGIVERS ||--o{ INPUTEVENTS_CV : CGID
    CAREGIVERS ||--o{ INPUTEVENTS_MV : CGID
    CAREGIVERS ||--o{ OUTPUTEVENTS : CGID
    CAREGIVERS ||--o{ PROCEDUREEVENTS_MV : CGID
```

图中 `D_ICD_DIAGNOSES`、`D_ICD_PROCEDURES` 到事实表的连线是常用逻辑连接；官方约束脚本中 ICD 字典外键并未全部启用。`INPUTEVENTS_CV` 不强制连 `D_ITEMS`，但实际分析时也常用 `ITEMID` 查项目含义。

## 3. 表分组

### 3.1 主实体表

- `PATIENTS`：患者人口学、出生/死亡日期、死亡标志。
- `ADMISSIONS`：住院记录、入出院时间、入院来源、保险、语言、婚姻、族裔、院内死亡。
- `ICUSTAYS`：ICU stay 记录、护理单元、入出 ICU 时间、LOS。
- `TRANSFERS`：院内病区/护理单元转运。
- `SERVICES`：服务科室变化。
- `CALLOUT`：ICU 转出/床位请求流程。

### 3.2 ICU 事件表

- `CHARTEVENTS`：ICU 观察和监测记录，是 MIMIC-III 最大表。
- `DATETIMEEVENTS`：值本身为时间戳的 ICU 事件。
- `INPUTEVENTS_CV`：CareVue 系统输入/输注事件。
- `INPUTEVENTS_MV`：MetaVision 系统输入/输注事件。
- `OUTPUTEVENTS`：尿量、引流量等输出事件。
- `PROCEDUREEVENTS_MV`：MetaVision ICU 操作事件。

### 3.3 编码、检验、药物、文本

- `DIAGNOSES_ICD`、`PROCEDURES_ICD`：ICD-9 诊断和操作编码。
- `CPTEVENTS`：CPT 事件。
- `DRGCODES`：DRG 分组。
- `LABEVENTS`：实验室检查结果。
- `MICROBIOLOGYEVENTS`：微生物培养、病原体、抗生素敏感性。
- `PRESCRIPTIONS`：处方。
- `NOTEEVENTS`：临床文本，包括出院小结、护理记录、放射报告等类别。

### 3.4 字典表

- `D_ITEMS`：ICU 项目字典。
- `D_LABITEMS`：实验室项目字典。
- `D_ICD_DIAGNOSES`：ICD-9 诊断字典。
- `D_ICD_PROCEDURES`：ICD-9 操作字典。
- `D_CPT`：CPT 分段字典。
- `CAREGIVERS`：记录人员/护理人员字典。

## 4. 表目录

| 表 | 行数 | 主键/重要键 | 说明 |
|---|---:|---|---|
| `PATIENTS` | 46,520 | PK `ROW_ID`，unique `SUBJECT_ID` | 患者人口学和死亡信息 |
| `ADMISSIONS` | 58,976 | PK `ROW_ID`，unique `HADM_ID` | 住院记录 |
| `ICUSTAYS` | 61,532 | PK `ROW_ID`，unique `ICUSTAY_ID` | ICU stay |
| `TRANSFERS` | 261,897 | PK `ROW_ID` | 院内转运 |
| `SERVICES` | 73,343 | PK `ROW_ID` | 服务科室变更 |
| `CALLOUT` | 34,499 | PK `ROW_ID` | ICU 转出/床位请求 |
| `CAREGIVERS` | 7,567 | PK `ROW_ID`，unique `CGID` | 记录人员字典 |
| `CHARTEVENTS` | 330,712,483 | PK `ROW_ID` | ICU 监护/观察事件 |
| `DATETIMEEVENTS` | 4,485,937 | PK `ROW_ID` | 时间型 ICU 事件 |
| `INPUTEVENTS_CV` | 17,527,935 | PK `ROW_ID` | CareVue 输入事件 |
| `INPUTEVENTS_MV` | 3,618,991 | PK `ROW_ID` | MetaVision 输入事件 |
| `OUTPUTEVENTS` | 4,349,218 | PK `ROW_ID` | 输出量事件 |
| `PROCEDUREEVENTS_MV` | 258,066 | PK `ROW_ID` | MetaVision ICU 操作事件 |
| `LABEVENTS` | 27,854,055 | PK `ROW_ID` | 实验室结果 |
| `MICROBIOLOGYEVENTS` | 631,726 | PK `ROW_ID` | 微生物结果 |
| `PRESCRIPTIONS` | 4,156,450 | PK `ROW_ID` | 住院处方 |
| `NOTEEVENTS` | 2,083,180 | PK `ROW_ID` | 临床文本 |
| `DIAGNOSES_ICD` | 651,047 | PK `ROW_ID` | ICD-9 诊断 |
| `PROCEDURES_ICD` | 240,095 | PK `ROW_ID` | ICD-9 操作 |
| `CPTEVENTS` | 573,146 | PK `ROW_ID` | CPT 事件 |
| `DRGCODES` | 125,557 | PK `ROW_ID` | DRG 编码 |
| `D_ITEMS` | 12,487 | PK `ROW_ID`，unique `ITEMID` | ICU 项目字典 |
| `D_LABITEMS` | 753 | PK `ROW_ID`，unique `ITEMID` | 实验室项目字典 |
| `D_ICD_DIAGNOSES` | 14,567 | PK `ROW_ID` | ICD-9 诊断字典 |
| `D_ICD_PROCEDURES` | 3,882 | PK `ROW_ID` | ICD-9 操作字典 |
| `D_CPT` | 134 | PK `ROW_ID` | CPT 字典 |

## 5. 关键连接关系

### 5.1 患者到住院

```sql
SELECT *
FROM patients p
JOIN admissions a
  ON p.subject_id = a.subject_id;
```

### 5.2 住院到 ICU stay

```sql
SELECT *
FROM admissions a
JOIN icustays i
  ON a.hadm_id = i.hadm_id;
```

### 5.3 ICU stay 到监测事件

```sql
SELECT ce.*, di.label, di.category
FROM chartevents ce
LEFT JOIN d_items di
  ON ce.itemid = di.itemid
WHERE ce.icustay_id = :icustay_id;
```

### 5.4 住院到检验

```sql
SELECT le.*, dl.label, dl.fluid, dl.category
FROM labevents le
LEFT JOIN d_labitems dl
  ON le.itemid = dl.itemid
WHERE le.hadm_id = :hadm_id;
```

### 5.5 住院到诊断

```sql
SELECT dx.*, dd.long_title
FROM diagnoses_icd dx
LEFT JOIN d_icd_diagnoses dd
  ON dx.icd9_code = dd.icd9_code
WHERE dx.hadm_id = :hadm_id;
```

### 5.6 住院到文本

```sql
SELECT subject_id, hadm_id, chartdate, charttime, category, description, text
FROM noteevents
WHERE hadm_id = :hadm_id;
```

## 6. 字段结构摘要

### 6.1 主实体

- `patients`：`row_id`, `subject_id`, `gender`, `dob`, `dod`, `dod_hosp`, `dod_ssn`, `expire_flag`
- `admissions`：`row_id`, `subject_id`, `hadm_id`, `admittime`, `dischtime`, `deathtime`, `admission_type`, `admission_location`, `discharge_location`, `insurance`, `language`, `religion`, `marital_status`, `ethnicity`, `edregtime`, `edouttime`, `diagnosis`, `hospital_expire_flag`, `has_chartevents_data`
- `icustays`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `dbsource`, `first_careunit`, `last_careunit`, `first_wardid`, `last_wardid`, `intime`, `outtime`, `los`
- `transfers`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `dbsource`, `eventtype`, `prev_careunit`, `curr_careunit`, `prev_wardid`, `curr_wardid`, `intime`, `outtime`, `los`
- `services`：`row_id`, `subject_id`, `hadm_id`, `transfertime`, `prev_service`, `curr_service`

### 6.2 ICU 事件

- `chartevents`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `itemid`, `charttime`, `storetime`, `cgid`, `value`, `valuenum`, `valueuom`, `warning`, `error`, `resultstatus`, `stopped`
- `datetimeevents`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `itemid`, `charttime`, `storetime`, `cgid`, `value`, `valueuom`, `warning`, `error`, `resultstatus`, `stopped`
- `inputevents_cv`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `charttime`, `itemid`, `amount`, `amountuom`, `rate`, `rateuom`, `storetime`, `cgid`, `orderid`, `linkorderid`, `stopped`, `newbottle`, `originalamount`, `originalamountuom`, `originalroute`, `originalrate`, `originalrateuom`, `originalsite`
- `inputevents_mv`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `starttime`, `endtime`, `itemid`, `amount`, `amountuom`, `rate`, `rateuom`, `storetime`, `cgid`, `orderid`, `linkorderid`, `ordercategoryname`, `secondaryordercategoryname`, `ordercomponenttypedescription`, `ordercategorydescription`, `patientweight`, `totalamount`, `totalamountuom`, `isopenbag`, `continueinnextdept`, `cancelreason`, `statusdescription`, `comments_editedby`, `comments_canceledby`, `comments_date`, `originalamount`, `originalrate`
- `outputevents`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `charttime`, `itemid`, `value`, `valueuom`, `storetime`, `cgid`, `stopped`, `newbottle`, `iserror`
- `procedureevents_mv`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `starttime`, `endtime`, `itemid`, `value`, `valueuom`, `location`, `locationcategory`, `storetime`, `cgid`, `orderid`, `linkorderid`, `ordercategoryname`, `secondaryordercategoryname`, `ordercategorydescription`, `isopenbag`, `continueinnextdept`, `cancelreason`, `statusdescription`, `comments_editedby`, `comments_canceledby`, `comments_date`

### 6.3 编码、检验、药物、文本

- `diagnoses_icd`：`row_id`, `subject_id`, `hadm_id`, `seq_num`, `icd9_code`
- `procedures_icd`：`row_id`, `subject_id`, `hadm_id`, `seq_num`, `icd9_code`
- `cptevents`：`row_id`, `subject_id`, `hadm_id`, `costcenter`, `chartdate`, `cpt_cd`, `cpt_number`, `cpt_suffix`, `ticket_id_seq`, `sectionheader`, `subsectionheader`, `description`
- `drgcodes`：`row_id`, `subject_id`, `hadm_id`, `drg_type`, `drg_code`, `description`, `drg_severity`, `drg_mortality`
- `labevents`：`row_id`, `subject_id`, `hadm_id`, `itemid`, `charttime`, `value`, `valuenum`, `valueuom`, `flag`
- `microbiologyevents`：`row_id`, `subject_id`, `hadm_id`, `chartdate`, `charttime`, `spec_itemid`, `spec_type_desc`, `org_itemid`, `org_name`, `isolate_num`, `ab_itemid`, `ab_name`, `dilution_text`, `dilution_comparison`, `dilution_value`, `interpretation`
- `prescriptions`：`row_id`, `subject_id`, `hadm_id`, `icustay_id`, `startdate`, `enddate`, `drug_type`, `drug`, `drug_name_poe`, `drug_name_generic`, `formulary_drug_cd`, `gsn`, `ndc`, `prod_strength`, `dose_val_rx`, `dose_unit_rx`, `form_val_disp`, `form_unit_disp`, `route`
- `noteevents`：`row_id`, `subject_id`, `hadm_id`, `chartdate`, `charttime`, `storetime`, `category`, `description`, `cgid`, `iserror`, `text`

## 7. 使用建议

1. 做 cohort 时建议先从 `ADMISSIONS` 或 `ICUSTAYS` 定义样本，再回连大表。
2. 查询 `CHARTEVENTS` 时必须先限制 `ICUSTAY_ID`、`ITEMID` 或时间窗口，否则扫描代价很高。
3. 合并 `INPUTEVENTS_CV` 与 `INPUTEVENTS_MV` 前要统一时间字段、剂量字段、单位字段和状态字段。
4. 诊断和操作只有 ICD-9，和 MIMIC-IV 对齐时需要处理 ICD-9/ICD-10 映射。
5. `NOTEEVENTS` 是混合文本表，做文本任务时通常先按 `CATEGORY` 和 `DESCRIPTION` 过滤。
6. `ROW_ID` 主要用于表内定位，不适合作为跨表临床键。

## 8. 一句话总结

MIMIC-III 的结构是“患者 -> 住院 -> ICU stay -> ICU 事件”的单 schema ICU 数据库，优点是主线清晰，缺点是大表集中、CareVue/MetaVision 并存、文本和事件都混在同一层，跨版本建模时需要先做标准化。
