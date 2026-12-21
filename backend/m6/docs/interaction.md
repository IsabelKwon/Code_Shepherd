3. Interaction Details: Linking the Inspector Panel
The knowledge graph screen serves as a high-level map; details should appear only when the user clicks, to keep the view uncluttered.

Initial state (Default): with the view spread out, allow sufficient vertical spacing between levels (dagLevelDistance) to minimize node overlap. Hide the text labels of L3 and L4 nodes, or show them only on hover, to reduce visual fatigue.

Focus activation (focusNodeId): when the user clicks a specific anti-pattern in L2 (e.g. SQLi),

a blue highlight ring appears on that node.

Only the edges and nodes directly or indirectly connected to it (SQLi ➔ RootCause ➔ Mechanism ➔ CodeExample) are clearly lit, while unrelated nodes are dimmed to semi-transparent (opacity 0.2).

At the same time, the slide-out panel on the right (GraphConceptInspector) opens and displays the actual Python/SQL guide code from L4, together with badges.

---

<!-- Korean original below -->

3. 인터랙션 디테일: 인터펙터 패널 연동
지식 그래프 화면은 거시적인 지도 역할을 하고, 세부 정보는 유저가 클릭했을 때 나와야 지저분하지 않습니다.

초기 상태 (Default): 화면이 넓게 퍼진 상태에서 노드 겹침을 최소화하기 위해 세로 층간 거리(dagLevelDistance)를 충분히 확보해 줍니다. L3, L4 노드들은 텍스트 라벨을 숨기거나 마우스를 올렸을 때(Hover)만 보이게 처리해 시각적 피로도를 낮춥니다.

포커싱 활성화 (focusNodeId): 유저가 L2의 특정 안티패턴(예: SQLi)을 클릭하면,

그 노드에 파란색 하이라이트 링이 켜집니다.

해당 노드와 직간접적으로 연결된 선과 노드들(SQLi ➔ RootCause ➔ Mechanism ➔ CodeExample)만 선명하게 불이 켜지고, 상관없는 다른 노드들은 반투명(Opacity 0.2)하게 암전 처리합니다.

동시에 우측 슬라이드 패널(GraphConceptInspector)이 열리며 L4의 실제 파이썬/SQL 가이드 코드를 배지와 함께 띄워줍니다.
