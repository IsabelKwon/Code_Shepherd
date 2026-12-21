# 📑 [Final Master Guidelines] 4-Layer Ontology Pipeline and APOC-Based Atomic Merge Policy

This document sets out backend development guidelines for preventing fragmentation and contamination of knowledge graph data, and for loading a clean technical knowledge network that is not tied to any particular framework or language into Neo4j atomically.

---

## 🏗️ 1. The 4-Layer Ontology Hierarchy (Schema Topology)

All knowledge loaded into the system must be classified exclusively into the **4-layer structure** below, maintaining a dependency tree that does not compromise the identity of the upper layers.

* **Layer 1: Concept (top-level concept node)**
* **Identity**: the essential **"problem phenomenon"**, **"security vulnerability attack"** or **"performance degradation pattern"** itself.
* **Label and type**: shares the `:Concept` label and is standardized into two types via the `concept_type` property: `'concept'` (security) or `'antipattern'` (performance).
* **Note**: to prevent the supernode problem, `Domain (Security, Performance)` is not created as a separate node; it is **handled only as an internal property of the Concept node (`c.domains = ['security']`) and as a dynamic label (`:Security`)**.


* **Layer 2: Sub-Features (dependent detail noun layer)**
* **Identity**: technical standard nouns that describe and support the Layer 1 concept.
* **Node types**: `Mechanism` (defense technique/solution), `RootCause` (root cause), `Component` (affected component)


* **Layer 3: CodeExample (implementation layer)**
* **Identity**: **language/framework-specific source code snippets** that put the Layer 2 `Mechanism` specification into practice.


* **Layer 4: YouTubeVideo (visual resource layer)**
* **Identity**: nodes for up-to-date recommended videos, retrieved and reranked based on Neo4j graph context data and cached with a time to live (TTL of 7 days), to support multi-faceted learning.



---

## ✍️ 2. Prompt Guidelines for LLM Data Extraction (Extractor)

Even when official guides or how-to documents are, by their nature, written around solutions (`Protection`), the LLM is required to **infer the underlying source vulnerability (Concept)** and build the 4-layer tree accordingly. In addition, to prevent text loss, documents are scanned in generous units of at least **30,000 characters (30k chunks)**.

The prompt is written in Korean; an English rendering is shown below. The Korean original follows at the end of this document.

```python
prompt = (
    "Extract the following document text as a JSON array conforming to the 4-layer ontology specification\n"
    "(Layer1 Concept [problem/vulnerability-centric] -> Layer2 Mechanism/RootCause/Component [dependent nouns] -> "
    "Layer3 CodeExample [implementation code] -> Layer4 YouTubeVideo [recommended videos]).\n"
    f"- framework: {metadata.get('framework') or ctx.get('framework')}\n"
    f"- language: {metadata.get('language') or ctx.get('lang')}\n"
    f"- allowed_domains (classify only within these): [{domain_hint}]\n"
    "Fields for each item: concept_name, concept_type, domains (chosen from allowed_domains), description_ko, "
    "aliases, root_cause, affected_components, "
    "mechanism(mechanism_name, code_examples[{lang, framework, code, description}]).\n\n"
    "## [Mandatory Constraints]\n"
    "1. Noise filtering: strictly ignore in description_ko any sentences unrelated to the technical body text, such as layout text, menus and banners.\n"
    "2. Enforced naming convention: concept_name must be a pure PascalCase noun without prefixes or hash suffixes. "
    "Correct: CsrfAttack, MemoryLeak. Incorrect: CsrfProtection (names of defenses are not allowed).\n"
    "3. Type restriction: classify the concept_type of each top-level object only as 'concept' (general concepts such as security vulnerabilities) or 'antipattern'.\n"
    "4. Problem-centric inferred extraction: even if the input document describes only a defense technique, such as 'CsrfProtection' or 'csrf-csrf package configuration', "
    "infer the 'essential vulnerability name' that the technique is meant to prevent (e.g. CSRF) and extract it as the top-level concept_name (Layer1), "
    "placing the defense code one level down, inside the mechanism array.\n"
    "5. Null handling: do not omit keys for fields with no information; set them explicitly to null or an empty array ([]).\n\n"
    # ... remainder omitted (linked to few-shot examples) ...
)

```

---

## 🧭 3. The Three Merge Business Policies of the Backend Pipeline

Loading raw AI-extracted data directly into the DB without scrutiny contaminates the knowledge network. The backend (`write_graph_task` in `pipeline.py`) enforces **the following three policy branches, based on the Resolver's verdict and the nature of the data nouns**.

```
[New data arrives]
       │
       ├─► [Case A] Resolver verdict == "MERGE" (duplicate concept found)
       │            └─► [Policy 1] Merge properties/aliases into the existing node (merge_core_concept)
       │
       ├─► [Case B] Resolver verdict == "RELATED_TO", but the name contains "Protection/Defense" (misextraction)
       │            └─► [Policy 2] Demote from the top level and transplant as a mechanism under the parent (transplant_as_mechanism)
       │
       └─► [Case C] Purely new data
                    └─► [Policy 3] Create a purely new Concept node and load the child sub-layers beneath it

```

* **[Policy 1] Strict Core Merge (handling genuine duplicates)**
* *Applicable case*: `CsrfAttack` ➔ judged to merge with the existing `CSRF` node.
* *Action*: do not create a new node; refine the description of the existing `target` node and **atomically merge the alias arrays of both records into a duplicate-free set (`apoc.coll.toSet`)**.


* **[Policy 2] Sub-Layer Displacement (demoting and transplanting a defense)**
* *Applicable case*: `CsrfProtection` slipped past the prompt and was mistakenly extracted as a top-level Concept, but the Resolver judged it to be related to the existing `CSRF` node.
* *Action*: do not promote `CsrfProtection` to a standalone L1 node. Forcibly demote its content into an L2 Mechanism node in snake_case (`csrf_protection`) and transplant it under its true owner, the `CSRF` node.


* **[Policy 3] L2 Sub-Layer Context-Aware Integration (dependent loading)**
* *Applicable case*: loading child layers such as `Mechanism`, `RootCause` and `Component`.
* *Action*: these cannot exist on their own in the global space. Only once a confirmed L1 parent node has been matched, **hold the parent's context lock and merge them beneath it with `[:MITIGATED_BY|CAUSED_BY|AFFECTS]` edges**.



---

## 💾 4. Specification of APOC-Based Idempotent Upsert Cypher Queries

The standard guide to the core idempotent queries to be executed within an atomic transaction (`begin_transaction`) in the repository layer (`neo4j_repo.py`).

### 1) [Policy 1 Implementation] Atomic Merge of Top-Level Core Concept Properties/Aliases

```cypher
MATCH (c:Concept {name: $target_name})
SET c.description_ko = COALESCE($description_ko, c.description_ko),
    c.aliases        = apoc.coll.toSet(c.aliases + $aliases),
    c.domains        = apoc.coll.toSet(c.domains + $domains),
    c.updated_at     = datetime()
RETURN c.name AS name

```

### 2) [Policy 2 Implementation] Transplanting a Mistakenly Promoted Defense Node Down as a Mechanism

```cypher
MATCH (parent:Concept {name: $target_name})
MERGE (m:Mechanism {name: $mechanism_name})
ON CREATE SET 
    m.description = $description,
    m.created_at = datetime()
MERGE (parent)-[:MITIGATED_BY]->(m)

```

### 3) [L3–L4 Implementation] Idempotent CodeExample Upsert Based on a Hash of the Source Code

Because a key built from concatenated strings causes cache locking when the source code changes, **the MD5 hash of the code body (`code_hash`) is mandated as the unique identifier key**.

```cypher
MERGE (ce:CodeExample {unq_id: $unq_id})
ON CREATE SET
    ce.lang              = $lang,
    ce.lang_version      = $lang_version,
    ce.framework         = $framework,
    ce.framework_version = $framework_version,
    ce.code              = $code,
    ce.description       = $description,
    ce.created_at        = datetime()
ON MATCH SET
    ce.description = $description,
    ce.updated_at  = datetime()
WITH ce
MATCH (m:Mechanism {name: $mechanism_name})
MERGE (m)-[:HAS_EXAMPLE]->(ce)

```

---

## 🚨 5. Exception Handling for Data Integrity Validation (Edge Cases)

* **Alias pollution filtering**: continuously monitor for, and block, solution nouns such as `"CSRFProtection"` entering the `aliases` array of the `CSRF` concept node. If aliases become polluted, on the next load the Resolver will MERGE entire valid defense documents into the core node, with severe consequences.
* **Idempotent code hash**: to prevent duplicate `CodeExample` nodes from being created within the same mechanism when only whitespace or a single comment line changes, normalize whitespace in Python and then compute an MD5 hash to build `unq_id`.

---

<!-- Korean original below -->

# 📑 [최종 마스터 지침서] 4-Layer 온톨로지 파이프라인 및 APOC 기반 원자적 머지 정책

본 문서는 지식 그래프 데이터의 파편화(Fragmentation)와 오염을 방지하고, 특정 프레임워크나 언어에 종속되지 않는 청정한 기술 지식 네트워크를 Neo4j에 원자적(Atomic)으로 적재하기 위한 백엔드 개발 지침이다.

---

## 🏗️ 1. 4-Layer 온톨로지 계층 헌법 (Schema 위상)

시스템에 적재되는 모든 지식은 무조건 아래의 **4-Layer 구조**로만 분류되어야 하며, 상위 레이어의 아이덴티티를 훼손하지 않는 종속 트리를 유지한다.

* **Layer 1: Concept (최상위 개념 노드)**
* **정체성**: 시스템의 본질적인 **'문제 현상'**, **'보안 취약점 공격'**, 또는 **'성능 저하 패턴'** 자체.
* **라벨 및 타입**: `:Concept` 라벨을 공유하며, `concept_type` 속성을 통해 `'concept'`(보안) 또는 `'antipattern'`(성능)으로 2원화하여 정형화한다.
* **특이사항**: 거대 밀집 노드(Supernode) 버그를 방지하기 위해 `Domain(Security, Performance)`은 독자 노드로 파지 않고, **Concept 노드의 내부 속성(`c.domains = ['security']`) 및 동적 라벨(`:Security`)로만 처리**한다.


* **Layer 2: Sub-Features (종속 상세 명사 레이어)**
* **정체성**: Layer 1 개념을 설명하고 보좌하는 기술 표준 규격 명사들.
* **노드 종류**: `Mechanism`(방어 기법/해결책), `RootCause`(근본 원인), `Component`(영향을 받는 컴포넌트)


* **Layer 3: CodeExample (구현부 레이어)**
* **정체성**: Layer 2의 `Mechanism` 규격을 실제로 돌아가게 만든 **특정 언어/프레임워크 종속적인 소스 코드 조각**.


* **Layer 4: YouTubeVideo (시각 자료 레이어)**
* **정체성**: 유저의 다각도 학습을 돕기 위해 Neo4j 그래프 맥락 데이터를 기반으로 Retrieval-Reranking하여 유효기간(TTL 7일) 단위로 캐싱하는 최신 추천 영상 노드.



---

## ✍️ 2. LLM 데이터 추출(Extractor) 프롬프트 가이드라인

공식 가이드나 How-To 문서의 특성상 해결책 중심(`Protection`)으로 기술되어 있더라도, LLM이 쫄지 않고 **배후의 원천 취약점(Concept)을 역산**하여 4-Layer 트리를 만들도록 강제한다. 또한 텍스트 유실 방지를 위해 문서는 최소 **30,000자(30k Chunk)** 단위로 넉넉하게 스캔한다.

```python
prompt = (
    "다음 문서 텍스트를 4-Layer 온톨로지 구조\n"
    "(Layer1 Concept[문제/취약점 중심] -> Layer2 Mechanism/RootCause/Component[종속 명사] -> "
    "Layer3 CodeExample[구현 코드] -> Layer4 YouTubeVideo[추천 영상]) 명세에 맞춰 JSON 배열로 추출하라.\n"
    f"- framework: {metadata.get('framework') or ctx.get('framework')}\n"
    f"- language: {metadata.get('language') or ctx.get('lang')}\n"
    f"- allowed_domains (이 중에서만 분류): [{domain_hint}]\n"
    "각 항목 필드: concept_name, concept_type, domains(allowed_domains 중에서 선택), description_ko, "
    "aliases, root_cause, affected_components, "
    "mechanism(mechanism_name, code_examples[{lang, framework, code, description}]).\n\n"
    "## [절대 엄수 제약 조건]\n"
    "1. 노이즈 차단: 레이아웃 텍스트, 메뉴, 배너 등 기술 본문과 무관한 문장은 description_ko에서 철저히 무시하라.\n"
    "2. 명명 규칙 강제: concept_name은 접두사/해시접미사를 배제한 순수 파스칼케이스(PascalCase) 명사여야 한다. "
    "올바른 예: CsrfAttack, MemoryLeak. 잘못된 예: CsrfProtection (방어책 명칭 금지).\n"
    "3. 타입 제한: 최상위 객체의 concept_type은 'concept'(보안 취약점 등 일반 개념) 또는 'antipattern' 중 하나로만 분류하라.\n"
    "4. 문제 중심 역산 추출: 입력 문서가 'CsrfProtection'이나 'csrf-csrf 패키지 설정'처럼 오직 방어 기법만 설명하고 있더라도, "
    "해당 기술이 막고자 하는 '본질적인 취약점 이름'(예: CSRF)을 역산하여 최상위 concept_name(Layer1)으로 추출하고, "
    "방어 코드는 그 아래의 mechanism 배열 내부로 격하시켜 위치시켜라.\n"
    "5. Null 처리: 정보가 없는 필드는 키를 누락시키지 말고 null 또는 빈 배열([])로 명시하라.\n\n"
    # ... 후략 (Few-Shot 예시 연동) ...
)

```

---

## 🧭 3. 백엔드 파이프라인의 3대 머지(Merge) 비즈니스 정책

AI가 추출한 원시 데이터를 맹신하여 DB에 바로 꽂으면 지식망이 오염된다. 백엔드(`pipeline.py`의 `write_graph_task`)는 **Resolver의 판정 결과와 데이터 명사 성격에 따라 다음 3가지 정책 분기**를 강제한다.

```
[신규 데이터 진입]
       │
       ├─► [상황 A] Resolver 판정 == "MERGE" (중복 개념 발견)
       │            └─► [정책 1] 기존 노드에 속성/별칭 병합 (merge_core_concept)
       │
       ├─► [상황 B] Resolver 판정 == "RELATED_TO" 이나, 이름에 "Protection/Defense" 포함 (오기출)
       │            └─► [정책 2] 최상위 격하 후 부모 밑으로 메커니즘 강제 이식 (transplant_as_mechanism)
       │
       └─► [상황 C] Pure New 데이터
                    └─► [정책 3] 순수 신규 Concept 노드 생성 및 하위 서브 레이어 종속 적재

```

* **[정책 1] Strict Core Merge (진짜 중복 처리)**
* *대상 케이스*: `CsrfAttack` ➔ 기존 `CSRF` 노드와 머지 판정 시.
* *행동*: 노드를 새로 파지 않고 기존 `target` 노드의 설명문을 보정하며, 두 데이터의 별칭 배열을 **중복 없는 집합(`apoc.coll.toSet`)으로 원자적 병합**한다.


* **[정책 2] Sub-Layer Displacement (방어책 격하 이식)**
* *대상 케이스*: 프롬프트를 우회하여 `CsrfProtection`이 최상위 Concept으로 오인 추출되었으나, Resolver가 기존 `CSRF` 노드와 연관성이 있다고 판정한 경우.
* *행동*: `CsrfProtection`을 L1 독립 노드로 승격시키지 않는다. 해당 노드의 본문을 스네이크케이스(`csrf_protection`) 형태의 L2 Mechanism 노드로 강제 강등 변환하여 진짜 주인인 `CSRF` 노드 밑으로 이식(`transplant`)한다.


* **[정책 3] L2 Sub-Layer Context-Aware Integration (종속 적재)**
* *대상 케이스*: `Mechanism`, `RootCause`, `Component` 등 하위 레이어 적재 시.
* *행동*: 이들은 전역 공간에 단독으로 존재할 수 없다. 무조건 확정된 L1 부모 노드가 매칭된 상태에서 **부모의 컨텍스트 락(Context Lock)을 쥐고 그 하위에 `[:MITIGATED_BY|CAUSED_BY|AFFECTS]` 엣지로 묶어서 머지**한다.



---

## 💾 4. APOC 기반 멱등성 Upsert Cypher 쿼리 명세

리포지토리 레이어(`neo4j_repo.py`)에서 원자적 트랜잭션(`begin_transaction`) 내에서 실행할 핵심 멱등성 쿼리 표준 가이드이다.

### 1) [정책 1 구현] 최상위 코어 개념 속성/알리아스 원자적 병합

```cypher
MATCH (c:Concept {name: $target_name})
SET c.description_ko = COALESCE($description_ko, c.description_ko),
    c.aliases        = apoc.coll.toSet(c.aliases + $aliases),
    c.domains        = apoc.coll.toSet(c.domains + $domains),
    c.updated_at     = datetime()
RETURN c.name AS name

```

### 2) [정책 2 구현] 격상 오기된 방어책 노드의 메커니즘 하향 이식 (Transplant)

```cypher
MATCH (parent:Concept {name: $target_name})
MERGE (m:Mechanism {name: $mechanism_name})
ON CREATE SET 
    m.description = $description,
    m.created_at = datetime()
MERGE (parent)-[:MITIGATED_BY]->(m)

```

### 3) [L3-L4 구현] 소스 코드 본문 해시 기반의 CodeExample 멱등성 Upsert

문자열 조합 키는 소스 코드 수정 시 캐시 락을 유발하므로, **코드 본문의 MD5 해시값(`code_hash`)을 유니크 식별자 키로 강제**한다.

```cypher
MERGE (ce:CodeExample {unq_id: $unq_id})
ON CREATE SET
    ce.lang              = $lang,
    ce.lang_version      = $lang_version,
    ce.framework         = $framework,
    ce.framework_version = $framework_version,
    ce.code              = $code,
    ce.description       = $description,
    ce.created_at        = datetime()
ON MATCH SET
    ce.description = $description,
    ce.updated_at  = datetime()
WITH ce
MATCH (m:Mechanism {name: $mechanism_name})
MERGE (m)-[:HAS_EXAMPLE]->(ce)

```

---

## 🚨 5. 데이터 무결성 검증 예외 처리 (Edge Case)

* **동의어 오염(Alias Pollution) 필터링**: `CSRF` 개념 노드의 `aliases` 배열에 `"CSRFProtection"` 같은 해결책 명사가 섞여 들어오는 것을 상시 모니터링하고 차단한다. 알리아스가 오염되면 Resolver가 다음 적재 시 멀쩡한 방어 문서를 통째로 코어 노드에 MERGE 시켜버리는 대참사가 난다.
* **Idempotent Code Hash**: 동일한 메커니즘 내에서 공백이나 주석 한 줄만 바뀌어도 `CodeExample` 노드가 중복 생성되는 것을 방지하기 위해, 파이썬 단에서 텍스트 공백 정형화 후 MD5 해싱을 수행하여 `unq_id`를 빌드한다.
