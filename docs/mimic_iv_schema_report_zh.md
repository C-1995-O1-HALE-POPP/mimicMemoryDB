# MIMIC-IV 数据表结构中文报告

生成日期：2026-06-09  
数据位置：`../mimic-iv`  
参考脚本：

- Core：`../mimic-code/mimic-iv/buildmimic/postgres`
- ED：`../mimic-code/mimic-iv-ed/buildmimic/postgres`
- Note：`../mimic-code/mimic-iv-note/buildmimic/postgres`

## 1. 总体定位

MIMIC-IV 是模块化的临床数据库。本地目录包含四个模块：

- `hosp`：住院和全院 EHR 数据。
- `icu`：ICU stay 和 ICU 事件。
- `ed`：急诊 stay、分诊、急诊生命体征、急诊诊断和用药相关数据。
- `note`：出院小结和放射报告文本。

MIMIC-IV 相比 MIMIC-III 的核心变化是：去掉普遍的 `ROW_ID`，采用自然键和组合键；用 `stay_id` 表示 ICU 或 ED 停留；诊断/操作编码加入 `icd_version`，同时支持 ICD-9 和 ICD-10；药物链路拆成医嘱、药房、处方、eMAR 和 ICU 输注。

核心连接主线是：

```text
hosp.patients
  -> hosp.admissions
      -> hosp.transfers
      -> hosp.diagnoses_icd / hosp.procedures_icd
      -> hosp.labevents / hosp.microbiologyevents
      -> hosp.poe / hosp.pharmacy / hosp.prescriptions / hosp.emar / hosp.emar_detail
      -> icu.icustays
          -> icu.chartevents / icu.inputevents / icu.ingredientevents / icu.outputevents / icu.procedureevents
      -> note.discharge / note.radiology
  -> ed.edstays
      -> ed.triage / ed.vitalsign / ed.diagnosis / ed.medrecon / ed.pyxis
```

## 2. MIMIC-IV 关系图

### 2.1 跨模块主关系

```mermaid
erDiagram
    HOSP_PATIENTS ||--o{ HOSP_ADMISSIONS : subject_id
    HOSP_PATIENTS ||--o{ ED_EDSTAYS : subject_id
    HOSP_ADMISSIONS ||--o{ HOSP_TRANSFERS : hadm_id
    HOSP_ADMISSIONS ||--o{ ICU_ICUSTAYS : hadm_id
    HOSP_ADMISSIONS ||--o{ NOTE_DISCHARGE : hadm_id
    HOSP_ADMISSIONS ||--o{ NOTE_RADIOLOGY : hadm_id
    ED_EDSTAYS }o--o| HOSP_ADMISSIONS : hadm_id

    ICU_ICUSTAYS ||--o{ ICU_CHARTEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_DATETIMEEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_INPUTEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_INGREDIENTEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_OUTPUTEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_PROCEDUREEVENTS : stay_id

    ED_EDSTAYS ||--o{ ED_TRIAGE : stay_id
    ED_EDSTAYS ||--o{ ED_VITALSIGN : stay_id
    ED_EDSTAYS ||--o{ ED_DIAGNOSIS : stay_id
    ED_EDSTAYS ||--o{ ED_MEDRECON : stay_id
    ED_EDSTAYS ||--o{ ED_PYXIS : stay_id
```

说明：`ED_EDSTAYS.stay_id` 和 `ICU_ICUSTAYS.stay_id` 是不同模块内的 stay 标识。跨 ED 和 ICU 分析时，应通过 `subject_id`、`hadm_id`、时间窗口连接，而不是直接用 `stay_id` 等值连接。

### 2.2 hosp 模块内部关系

```mermaid
erDiagram
    HOSP_PATIENTS ||--o{ HOSP_ADMISSIONS : subject_id
    HOSP_ADMISSIONS ||--o{ HOSP_DIAGNOSES_ICD : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_PROCEDURES_ICD : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_LABEVENTS : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_MICROBIOLOGYEVENTS : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_DRGCODES : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_HCPCSEVENTS : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_SERVICES : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_TRANSFERS : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_POE : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_PHARMACY : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_PRESCRIPTIONS : hadm_id
    HOSP_ADMISSIONS ||--o{ HOSP_EMAR : hadm_id

    HOSP_D_ICD_DIAGNOSES ||--o{ HOSP_DIAGNOSES_ICD : icd_code_icd_version
    HOSP_D_ICD_PROCEDURES ||--o{ HOSP_PROCEDURES_ICD : icd_code_icd_version
    HOSP_D_LABITEMS ||--o{ HOSP_LABEVENTS : itemid
    HOSP_D_HCPCS ||--o{ HOSP_HCPCSEVENTS : hcpcs_cd

    HOSP_POE ||--o{ HOSP_POE_DETAIL : poe_id
    HOSP_POE ||--o{ HOSP_PHARMACY : poe_id
    HOSP_POE ||--o{ HOSP_PRESCRIPTIONS : poe_id
    HOSP_POE ||--o{ HOSP_EMAR : poe_id
    HOSP_PHARMACY ||--o{ HOSP_PRESCRIPTIONS : pharmacy_id
    HOSP_PHARMACY ||--o{ HOSP_EMAR : pharmacy_id
    HOSP_EMAR ||--o{ HOSP_EMAR_DETAIL : emar_id
```

图中 `pharmacy_id`、`poe_id` 的多条药物链路用于表达常见分析路径；实际表约束并非每条逻辑连接都以外键形式强制。

### 2.3 icu 模块内部关系

```mermaid
erDiagram
    ICU_ICUSTAYS ||--o{ ICU_CHARTEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_DATETIMEEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_INPUTEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_INGREDIENTEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_OUTPUTEVENTS : stay_id
    ICU_ICUSTAYS ||--o{ ICU_PROCEDUREEVENTS : stay_id

    ICU_D_ITEMS ||--o{ ICU_CHARTEVENTS : itemid
    ICU_D_ITEMS ||--o{ ICU_DATETIMEEVENTS : itemid
    ICU_D_ITEMS ||--o{ ICU_INPUTEVENTS : itemid
    ICU_D_ITEMS ||--o{ ICU_INGREDIENTEVENTS : itemid
    ICU_D_ITEMS ||--o{ ICU_OUTPUTEVENTS : itemid
    ICU_D_ITEMS ||--o{ ICU_PROCEDUREEVENTS : itemid

    ICU_CAREGIVER ||--o{ ICU_CHARTEVENTS : caregiver_id
    ICU_CAREGIVER ||--o{ ICU_DATETIMEEVENTS : caregiver_id
    ICU_CAREGIVER ||--o{ ICU_INPUTEVENTS : caregiver_id
    ICU_CAREGIVER ||--o{ ICU_OUTPUTEVENTS : caregiver_id
    ICU_CAREGIVER ||--o{ ICU_PROCEDUREEVENTS : caregiver_id
```

`ingredientevents` 在本地数据和建表脚本中存在，但官方 core 行数校验脚本未列出；实际使用时通常和 `inputevents` 通过 `orderid`、`linkorderid`、`itemid`、时间窗口共同理解。

### 2.4 ed 与 note 模块关系

```mermaid
erDiagram
    ED_EDSTAYS ||--o{ ED_TRIAGE : stay_id
    ED_EDSTAYS ||--o{ ED_VITALSIGN : stay_id
    ED_EDSTAYS ||--o{ ED_DIAGNOSIS : stay_id
    ED_EDSTAYS ||--o{ ED_MEDRECON : stay_id
    ED_EDSTAYS ||--o{ ED_PYXIS : stay_id

    NOTE_DISCHARGE ||--o{ NOTE_DISCHARGE_DETAIL : note_id
    NOTE_RADIOLOGY ||--o{ NOTE_RADIOLOGY_DETAIL : note_id
```

ED 模块通过 `subject_id`、可选的 `hadm_id` 与 `hosp` 连接。Note 模块通过 `subject_id`、`hadm_id` 与 `hosp` 连接，其中 `radiology.hadm_id` 可为空。

## 3. 模块一：hosp

`hosp` 是 MIMIC-IV 的住院核心模块。本地大小约 45GB，主要大表包括 `labevents`、`emar_detail`、`emar`、`poe`、`pharmacy`、`prescriptions`。

### 3.1 hosp 表目录

| 表 | 行数 | 主键/重要键 | 说明 |
|---|---:|---|---|
| `patients` | 364,627 | PK `subject_id` | 患者人口学、锚定年龄/年份、死亡日期 |
| `admissions` | 546,028 | PK `hadm_id` | 住院记录 |
| `transfers` | 2,413,581 | PK `transfer_id` | 院内转运 |
| `services` | 593,071 | PK `hadm_id, transfertime, curr_service` | 服务科室变更 |
| `diagnoses_icd` | 6,364,488 | PK `hadm_id, seq_num, icd_code, icd_version` | 诊断编码 |
| `procedures_icd` | 859,655 | PK `hadm_id, seq_num, icd_code, icd_version` | 操作编码 |
| `d_icd_diagnoses` | 112,107 | PK `icd_code, icd_version` | 诊断字典 |
| `d_icd_procedures` | 86,423 | PK `icd_code, icd_version` | 操作字典 |
| `d_labitems` | 1,650 | PK `itemid` | 实验室项目字典 |
| `d_labitems_min_1` | 976 | 本地辅助表 | 本地实验室项目频次辅助表 |
| `labevents` | 158,374,764 | PK `labevent_id` | 实验室结果 |
| `microbiologyevents` | 3,988,224 | PK `microevent_id` | 微生物结果 |
| `drgcodes` | 761,856 | 无显式 PK | DRG 编码 |
| `d_hcpcs` | 89,208 | PK `code` | HCPCS 字典 |
| `hcpcsevents` | 186,074 | PK `hadm_id, hcpcs_cd, seq_num` | HCPCS 事件 |
| `omr` | 7,753,027 | 无显式 PK | 门诊/测量结果 |
| `provider` | 42,244 | `provider_id` | 医疗提供者 ID |
| `poe` | 52,212,109 | PK `poe_id` | 医嘱 |
| `poe_detail` | 8,504,982 | PK `poe_id, field_name` | 医嘱明细 |
| `pharmacy` | 17,847,567 | PK `pharmacy_id` | 药房订单 |
| `prescriptions` | 20,292,611 | PK `pharmacy_id, drug_type, drug` | 处方 |
| `emar` | 42,808,593 | PK `emar_id` | 电子给药记录 |
| `emar_detail` | 87,371,064 | 无显式 PK | 给药明细 |

### 3.2 hosp 字段摘要

- `patients`：`subject_id`, `gender`, `anchor_age`, `anchor_year`, `anchor_year_group`, `dod`
- `admissions`：`subject_id`, `hadm_id`, `admittime`, `dischtime`, `deathtime`, `admission_type`, `admit_provider_id`, `admission_location`, `discharge_location`, `insurance`, `language`, `marital_status`, `race`, `edregtime`, `edouttime`, `hospital_expire_flag`
- `transfers`：`subject_id`, `hadm_id`, `transfer_id`, `eventtype`, `careunit`, `intime`, `outtime`
- `diagnoses_icd`：`subject_id`, `hadm_id`, `seq_num`, `icd_code`, `icd_version`
- `procedures_icd`：`subject_id`, `hadm_id`, `seq_num`, `chartdate`, `icd_code`, `icd_version`
- `labevents`：`labevent_id`, `subject_id`, `hadm_id`, `specimen_id`, `itemid`, `order_provider_id`, `charttime`, `storetime`, `value`, `valuenum`, `valueuom`, `ref_range_lower`, `ref_range_upper`, `flag`, `priority`, `comments`
- `microbiologyevents`：`microevent_id`, `subject_id`, `hadm_id`, `micro_specimen_id`, `order_provider_id`, `chartdate`, `charttime`, `spec_itemid`, `spec_type_desc`, `test_seq`, `storedate`, `storetime`, `test_itemid`, `test_name`, `org_itemid`, `org_name`, `isolate_num`, `quantity`, `ab_itemid`, `ab_name`, `dilution_text`, `dilution_comparison`, `dilution_value`, `interpretation`, `comments`
- `poe`：`poe_id`, `poe_seq`, `subject_id`, `hadm_id`, `ordertime`, `order_type`, `order_subtype`, `transaction_type`, `discontinue_of_poe_id`, `discontinued_by_poe_id`, `order_provider_id`, `order_status`
- `pharmacy`：`subject_id`, `hadm_id`, `pharmacy_id`, `poe_id`, `starttime`, `stoptime`, `medication`, `proc_type`, `status`, `entertime`, `verifiedtime`, `route`, `frequency`, `disp_sched`, `infusion_type`, `sliding_scale`, `lockout_interval`, `basal_rate`, `one_hr_max`, `doses_per_24_hrs`, `duration`, `duration_interval`, `expiration_value`, `expiration_unit`, `expirationdate`, `dispensation`, `fill_quantity`
- `prescriptions`：`subject_id`, `hadm_id`, `pharmacy_id`, `poe_id`, `poe_seq`, `order_provider_id`, `starttime`, `stoptime`, `drug_type`, `drug`, `formulary_drug_cd`, `gsn`, `ndc`, `prod_strength`, `form_rx`, `dose_val_rx`, `dose_unit_rx`, `form_val_disp`, `form_unit_disp`, `doses_per_24_hrs`, `route`
- `emar`：`subject_id`, `hadm_id`, `emar_id`, `emar_seq`, `poe_id`, `pharmacy_id`, `enter_provider_id`, `charttime`, `medication`, `event_txt`, `scheduletime`, `storetime`
- `emar_detail`：`subject_id`, `emar_id`, `emar_seq`, `parent_field_ordinal`, `administration_type`, `pharmacy_id`, `barcode_type`, `reason_for_no_barcode`, `complete_dose_not_given`, `dose_due`, `dose_due_unit`, `dose_given`, `dose_given_unit`, `product_amount_given`, `product_unit`, `product_code`, `product_description`, `infusion_rate`, `route`, `site`, `side`

## 4. 模块二：icu

`icu` 模块保存 ICU stay 和 ICU 期间的事件。本地大小约 46GB，最大表是 `chartevents`，约 4.33 亿行。

### 4.1 icu 表目录

| 表 | 行数 | 主键/重要键 | 说明 |
|---|---:|---|---|
| `icustays` | 94,458 | PK `stay_id` | ICU stay 主表 |
| `d_items` | 4,095 | PK `itemid` | ICU 项目字典 |
| `caregiver` | 未列入校验 | `caregiver_id` | 记录人员 ID |
| `chartevents` | 432,997,491 | 无显式 PK | ICU 监护/观察事件 |
| `datetimeevents` | 9,979,761 | PK `stay_id, itemid, charttime` | 时间型 ICU 事件 |
| `inputevents` | 10,953,713 | PK `orderid, itemid` | ICU 输入/输注 |
| `ingredientevents` | 14,253,480 | 本地计数 | ICU 输入成分明细 |
| `outputevents` | 5,359,395 | PK `stay_id, charttime, itemid` | ICU 输出量 |
| `procedureevents` | 808,706 | PK `orderid` | ICU 操作事件 |

### 4.2 icu 字段摘要

- `icustays`：`subject_id`, `hadm_id`, `stay_id`, `first_careunit`, `last_careunit`, `intime`, `outtime`, `los`
- `d_items`：`itemid`, `label`, `abbreviation`, `linksto`, `category`, `unitname`, `param_type`, `lownormalvalue`, `highnormalvalue`
- `chartevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `charttime`, `storetime`, `itemid`, `value`, `valuenum`, `valueuom`, `warning`
- `datetimeevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `charttime`, `storetime`, `itemid`, `value`, `valueuom`, `warning`
- `inputevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `starttime`, `endtime`, `storetime`, `itemid`, `amount`, `amountuom`, `rate`, `rateuom`, `orderid`, `linkorderid`, `ordercategoryname`, `secondaryordercategoryname`, `ordercomponenttypedescription`, `ordercategorydescription`, `patientweight`, `totalamount`, `totalamountuom`, `isopenbag`, `continueinnextdept`, `statusdescription`, `originalamount`, `originalrate`
- `ingredientevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `starttime`, `endtime`, `storetime`, `itemid`, `amount`, `amountuom`, `rate`, `rateuom`, `orderid`, `linkorderid`, `statusdescription`, `originalamount`, `originalrate`
- `outputevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `charttime`, `storetime`, `itemid`, `value`, `valueuom`
- `procedureevents`：`subject_id`, `hadm_id`, `stay_id`, `caregiver_id`, `starttime`, `endtime`, `storetime`, `itemid`, `value`, `valueuom`, `location`, `locationcategory`, `orderid`, `linkorderid`, `ordercategoryname`, `ordercategorydescription`, `patientweight`, `isopenbag`, `continueinnextdept`, `statusdescription`, `originalamount`, `originalrate`

## 5. 模块三：ed

`ed` 模块保存急诊就诊数据。它有自己的 `stay_id`，和 ICU 的 `stay_id` 属于不同模块，不能直接混用。`edstays.hadm_id` 可以为空，说明急诊就诊不一定对应一次住院。

| 表 | 行数 | 说明 |
|---|---:|---|
| `edstays` | 425,087 | 急诊 stay 主表 |
| `triage` | 425,087 | 分诊体征、疼痛、主诉、acuity |
| `vitalsign` | 1,564,610 | 急诊期间生命体征 |
| `diagnosis` | 899,050 | 急诊诊断 |
| `medrecon` | 2,987,342 | 用药核对 |
| `pyxis` | 1,586,053 | 急诊药柜/取药相关记录 |

字段摘要：

- `edstays`：`subject_id`, `hadm_id`, `stay_id`, `intime`, `outtime`, `gender`, `race`, `arrival_transport`, `disposition`
- `triage`：`subject_id`, `stay_id`, `temperature`, `heartrate`, `resprate`, `o2sat`, `sbp`, `dbp`, `pain`, `acuity`, `chiefcomplaint`
- `vitalsign`：`subject_id`, `stay_id`, `charttime`, `temperature`, `heartrate`, `resprate`, `o2sat`, `sbp`, `dbp`, `rhythm`, `pain`
- `diagnosis`：`subject_id`, `stay_id`, `seq_num`, `icd_code`, `icd_version`, `icd_title`
- `medrecon`：`subject_id`, `stay_id`, `charttime`, `name`, `gsn`, `ndc`, `etc_rn`, `etccode`, `etcdescription`
- `pyxis`：`subject_id`, `stay_id`, `charttime`, `med_rn`, `name`, `gsn_rn`, `gsn`

## 6. 模块四：note

`note` 模块把文本从核心结构化数据中拆出来。本地包含出院小结和放射报告。

| 表 | 行数 | 说明 |
|---|---:|---|
| `discharge` | 331,793 | 出院小结文本 |
| `discharge_detail` | 186,138 | 出院小结结构化字段 |
| `radiology` | 2,321,355 | 放射报告文本 |
| `radiology_detail` | 6,046,121 | 放射报告结构化字段 |

字段摘要：

- `discharge`：`note_id`, `subject_id`, `hadm_id`, `note_type`, `note_seq`, `charttime`, `storetime`, `text`
- `discharge_detail`：`note_id`, `subject_id`, `field_name`, `field_value`, `field_ordinal`
- `radiology`：`note_id`, `subject_id`, `hadm_id`, `note_type`, `note_seq`, `charttime`, `storetime`, `text`
- `radiology_detail`：`note_id`, `subject_id`, `field_name`, `field_value`, `field_ordinal`

`radiology.hadm_id` 可以为空；文本分析时应保留 `subject_id` 作为兜底连接键。

## 7. 常用连接路径

### 7.1 患者到住院

```sql
SELECT *
FROM mimiciv_hosp.patients p
JOIN mimiciv_hosp.admissions a
  ON p.subject_id = a.subject_id;
```

### 7.2 住院到 ICU stay

```sql
SELECT *
FROM mimiciv_hosp.admissions a
JOIN mimiciv_icu.icustays i
  ON a.hadm_id = i.hadm_id;
```

### 7.3 ICU stay 到监测事件

```sql
SELECT ce.*, di.label, di.category
FROM mimiciv_icu.chartevents ce
LEFT JOIN mimiciv_icu.d_items di
  ON ce.itemid = di.itemid
WHERE ce.stay_id = :stay_id;
```

### 7.4 住院到实验室

```sql
SELECT le.*, dl.label, dl.fluid, dl.category
FROM mimiciv_hosp.labevents le
LEFT JOIN mimiciv_hosp.d_labitems dl
  ON le.itemid = dl.itemid
WHERE le.hadm_id = :hadm_id;
```

### 7.5 医嘱到药房到给药

```sql
SELECT p.subject_id, p.hadm_id, p.poe_id, ph.pharmacy_id, e.emar_id
FROM mimiciv_hosp.poe p
LEFT JOIN mimiciv_hosp.pharmacy ph
  ON p.poe_id = ph.poe_id
LEFT JOIN mimiciv_hosp.emar e
  ON ph.pharmacy_id = e.pharmacy_id
WHERE p.hadm_id = :hadm_id;
```

### 7.6 ED stay 到住院

```sql
SELECT ed.*, a.admittime, a.dischtime
FROM mimiciv_ed.edstays ed
LEFT JOIN mimiciv_hosp.admissions a
  ON ed.hadm_id = a.hadm_id;
```

### 7.7 Note 到住院

```sql
SELECT n.note_id, n.subject_id, n.hadm_id, n.charttime, n.text
FROM mimiciv_note.discharge n
JOIN mimiciv_hosp.admissions a
  ON n.hadm_id = a.hadm_id;
```

## 8. 使用建议

1. 写 SQL 时显式加 schema 前缀，例如 `mimiciv_hosp.admissions`、`mimiciv_icu.chartevents`，避免同名字段误用。
2. `stay_id` 在 ICU 和 ED 中语义不同，应连对应模块的主表：ICU 连 `icu.icustays`，ED 连 `ed.edstays`。
3. `chartevents`、`labevents`、`emar_detail` 都是超大表，先定义 cohort，再用 `subject_id`、`hadm_id`、`stay_id`、`itemid`、时间窗口过滤。
4. 诊断和操作必须同时保留 `icd_code` 与 `icd_version`。
5. 药物研究要区分医嘱、处方、药房订单、实际给药和 ICU 输注，不能简单把所有药物表直接 union。
6. Note 模块没有在本地脚本中声明外键，但逻辑上通过 `subject_id`、`hadm_id` 连接 `hosp`。
7. `itemid` 只在各自字典内有意义，ICU `d_items.itemid` 和实验室 `d_labitems.itemid` 不应混用。

## 9. 一句话总结

MIMIC-IV 是“住院 hosp 为骨架，ICU/ED/Note 为模块”的现代化 EHR 数据库。它比 MIMIC-III 更适合按临床流程建模，但药物、文本、急诊和 ICU 事件被拆得更细，分析前必须先确定事件语义和连接层级。
