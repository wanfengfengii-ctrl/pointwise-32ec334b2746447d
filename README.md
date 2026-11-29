# 公益讲堂旁白导播

社区公益讲堂的编稿员冻结有序讲词，配音编辑提交整段音样，导播按实际播完的句子接替声源，交班员按原号查阅实播场册。样例中的 `s1` 与 `s3` 讲词相同，各有一个位置。音样是用于本地验收的固定字节。服务把实际合成出声记入持久事件表，可按顺序读回实际使用的字节、句号与出处。

## 运行

使用 Python 3.11 标准库。在控制台物化后的项目根目录运行完整回归。

```sh
python3 -B check_project.py
```

也可直接发现测试或运行演示。测试在独立临时库启动真实 HTTP 服务，演示在临时目录完成冻结、发行、顺播、接替、换样、迟到请求拒绝与收场。

```sh
python3 -B -m unittest discover -s tests -t .
python3 -B -m samples.demo
```

手动运行时，在两个终端分别启动编辑和导播服务。服务只监听 `127.0.0.1`，启动时打印监听端口。可传 `--port 0` 让系统选择端口。数据库路径由调用方指定。重开原库会保留已确认稿、发行、实播事件、原执和场册。服务初始化建立表，样例由调用方显式提交。

```sh
python3 -B -m edition.http editing.db --port 8765
python3 -B -m air.http air.db http://127.0.0.1:8765 --port 8766
```

## 编辑 API

所有 POST 接受 JSON 对象。字符串标识用非空字符串，数据库分配的稿号、发行号和原件号用正整数。路径中的文本标识需 URL 编码。

| 请求 | 输入或返回 |
| --- | --- |
| `POST /freeze` | `script_id`、`base_revision` 与按序的 `sentences`，每句含 `id`、`text`。首稿基础修订填 `0`，以后填该稿当前修订号。返回 `frozen_id`、`revision`、`sentences` 与 `sentence_ids`。 |
| `GET /scripts/{frozen_id}` | 任一已确认稿的固定内容与句序。 |
| `POST /release` | `take_id`、`frozen_id` 与按序的 `segments`。每段含 `segment_id`、`sentence_ids` 和 `payload_b64`。返回 `release_id` 与逐段 `ordinal`、完整句域、`original_id`、`digest`。段序号由零起算。 |
| `GET /proofs/{take_id}` | 录次的现用校样。 |
| `GET /releases/{release_id}` | 指定发行的固定稿号和整段出处，含上一发行号。 |
| `GET /originals/{original_id}` | 读回确切原件的 `payload_b64` 与 SHA-256 `digest`。已退役原件返回 410。 |
| `POST /replace` | `previous_release_id` 与符合发行字段的 `replacement`。替代件须属同稿同录次。返回新 `release` 和旧原件逐件 `old_originals`，状态为 `retained` 或 `retired`。 |

发行逐段比较冻结稿中的整数位置，并要求所有段依提交顺序拼接为整个句号序列。空段、重叠、缺漏、未知句号和倒序都拒发。`invalid_take_coverage` 附带 `proof`，其中包含缺句、重复句号、未知句号及不连续段。音样采用非空的严格 Base64 字节，原件号按每次验收分配。同一字节的两次录音可以拥有独立出处。发行和换样失败会回滚本次原件及指向变更。

## 导播 API

| 请求 | 输入或返回 |
| --- | --- |
| `POST /open` | `show_id`、`frozen_id` 和 `take_id`。返回起播发行 `active_release_id`、已核实进度 `position` 和 `next_sentence`。错稿或未发行的录次无法开场。 |
| `POST /advance` | `show_id`、`request_id`、`release_id`、`segment_id`。成功返回 `played` 和含实播序号、完整句域、确切原件与摘要的 `receipt`。`Prefer: respond-async` 允许先登记为 `pending`，同号同参再次 POST 即可续核。待核时 `receipt` 为 null，相关进度等待核实。 |
| `POST /handoff` | `show_id`、`request_id` 和替代 `take_id`。找不到恰接下一句的完整段时返回 `pending`，甲可继续播。已核实进度推进后重判，也可用该号继续办理。确认返回 `confirmed`、句界与固定的乙首段出处。 |
| `GET /result/{show_id}/{request_id}` | 查回已登记的待核状态或原结果。未知号返回 404。 |
| `GET /shows/{show_id}` | 当前授权发行、已核实位置和封场状态。 |
| `GET /audible/{show_id}` | 实际合成出声事件，按从 1 起算的实播序号排列。 |
| `GET /originals/{original_id}` | 按确切原件号查验音样。 |
| `POST /close` | `show_id`、`request_id`。缺句或播放待核返回 `incomplete`，附缺句及待核号，可续播后用原号再核。齐备时返回 `fixed` 和固定场册并封场。 |
| `GET /close/{show_id}/{request_id}` | 复领未齐结果或固定场册。 |

每场可办一次接替。接替确认之前，乙必须在下一实际句号开始整段播放，且选定版的待播原件已获得保管。接替确认与实际出声分别留据。已确认的接替可以先撤下甲，乙随后按确认版实播。迟到甲段不得首次出声，已播的甲段仍可复领原执。同号跨操作或改参返回 409。参数错误返回 400，未知资源返回 404，业务冲突返回 409，内容、稿序或原件校验失败返回 422。服务暂不可用时可能返回 503。已受理而尚未核实的出声和保管会保留原号供续办。

编辑库把校样、普通领播、接替和已播查验分开保管。换样清理已解除全部用途的旧字节。导播库保存场次、接替原单、实际出声、首执和场册。开场领播、定版接替、原件读回及保管结清由两端通过本机 HTTP 交接。实播核实后先在编辑端建立查验用途，再结清导播首执及进度。场册按实际序号固定逐段出处，读取场册可以独立于当前校样。
