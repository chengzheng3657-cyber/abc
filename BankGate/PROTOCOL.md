# 门禁端口接入说明

## 传输与授权

请求地址为 `http://127.0.0.1:8765/v1/<操作名>`，使用 POST、UTF-8 和 `Content-Type: application/json`。请求头 `Authorization: Bearer <密钥>` 使用对应角色的密钥。请求体是一个 JSON 对象，无字段时发送 `{}`。报文不得超过 16 MiB。服务拒绝重复字段、非有限数值和分块编码。成功响应包含 `ok` 和 `data`，请求失败包含 `ok=false` 和 `error`。业务拒绝、认证失败及保护停机也可能作为正常业务响应返回，必须检查具体字段。

| 角色 | 本地密钥 | 操作 |
|---|---|---|
| 调试管理 | admin.key | analyze、configure、limits、learn、enroll、revoke、clean_begin |
| 设备网关 | device.key | frame、contact、verify、stop |
| 监控中心 | monitor.key | status、check、events、ack |

`client.py` 根据操作读取指定目录中的密钥。向不同前端分发各自的密钥，避免将管理凭据交给设备网关。使用 `python3 client.py 操作名 文件路径` 提交文件中的 JSON 对象。文件路径为 `-` 时读取标准输入。连续设备帧可用 `python3 client.py frame --stream`，每行一个对象并逐行返回结果。进程内前端也可以使用 `client.post(port, route, body, token)`。采集文件仅由客户端读取，服务端通过端口接收全部现场参数。

## 运行参数

`configure` 接收以下全部字段。除明确说明的检查范围外，数值由现场试验或安全策略确定。启动参数缺漏、启动期长于运行时限或角度节点不完整时拒绝配置。成功配置后清除旧行程参数、运行基准和质量状态，需重新提交限位与标定记录。人员权限和审计流水保留。变更采集设备或坐标体系后，应复核并重新登记相关人员模板。

| 字段 | 含义及单位 |
|---|---|
| sample_ms、timeout_ms | 固定采样周期 30 至 100 毫秒。反馈超时大于采样周期且不超过 200 毫秒 |
| ir_count、max_ir、min_clear_ir | 红外通道数 1 至 32，接收器量程上限，各通道必须超过的原始净空值。学习阶段和运行阶段均检查此值，漂移补偿不得抵消净空不足。全流程统一量纲 |
| angles、temps | 严格升序的标定中心节点数组，各 2 至 128 项，单位为度及摄氏度。位置首末节点等于下限位及上限位 |
| bin_capacity | 每个位置或位置温度组合的样本容量，2 至 4096。位置数、温度数和容量的乘积不得超过 200 万 |
| rated_a、rated_v、min_v | 额定电流 A、额定驱动电压 V、维持稳定运行的最低电压 V |
| ramp_ms、settle_ms | 软启动时间常数 300 至 1000 毫秒，实际启动期为该值的 3 倍。稳定窗口 100 至 500 毫秒，至少包含两个采样周期 |
| brake_deg、limit_deg | 开始减速的剩余角度、限位允许误差，后者应更小 |
| travel_ms、lock_ms | 单次操作总时限 1000 至 600000 毫秒且大于 3 倍启动时间常数与稳定窗口之和，锁具或到位确认时限 100 至 60000 毫秒 |
| ir_gain、ir_margin | 包络放大系数 2 至 3，最小安全余量比例 0.03 至 0.08 |
| trip_a、rise_a_s | 突发负载的正向电流偏差 A 及偏差变化率 A/s，二者均超限才判定为突发阻力 |
| drag_a、drag_ms | 缓变阻力电流偏差 A 及连续超限时长毫秒 |
| min_points、pair_radius、pair_angle | 最少有效特征点 3 至 512，归一化空间配对容差大于 0 且至多 1，方向容差大于 0 且至多 π/2 弧度 |
| fail_limit、idle_ms、capture_ms | 连续认证失败告警次数、无交互恢复时长毫秒、采集许可有效期毫秒 |
| quality_size、trend_size、clean_count | 质量评分窗口 30 至 100 次，污染识别窗口 10 至 30 次，洁净标定及连续更新所需样本数 2 至 1000 |
| weights | 按信噪比、有效点数、对比度排列的三个非负权重，合计为 1 |
| clean_level、adjust_level | 洁净判定阈值及薄膜污染校正触发阈值，均在 0 至 1 之间，后者不高于前者 |
| min_loss、spread | 分项最小下降幅度大于 0 且至多 1，下降离散度阈值 0.03 至 0.08 |
| warning_count、drop_count、drop_rate | 清洁预警基础次数、连续衰减次数、健康指数每秒下降速率阈值 |
| validation | 匹配阈值标定对象，结构见下文 |

`validation` 中 `candidates` 是严格升序的候选阈值数组，取值大于 0 且至多 1。`far_limit` 是允许的认假率上限。`clean` 是洁净样本组，`affected` 是各受控污染状态的样本组数组。每组包含 `genuine` 与 `impostor` 两组实测相似度数组，分别来自授权本人比对与非本人比对。分值范围为 0 至 1。按非本人分数达到阈值的比例检查认假率，同时排除没有任何本人样本通过的候选值。若污染验证组为空或没有符合要求的下限，关闭下调补偿。

## 限位和基准学习

`limits` 接收编码器量程 `encoder_min`、`encoder_max` 和现场测得的 `closed`、`opened`，全部使用角度。全开角度须大于全闭角度且行程大于两倍减速距离。更新限位会使旧运行基准失效。

`learn` 需要收到新鲜、已解锁、已停机、无急停和故障且红外通道净空的 `frame`。请求包括静止状态等周期角度数组 `stationary` 及完整行程数组 `runs`。静止采样至少 3 项。上行和下行各至少两次，每次行程包含以下字段。

| 字段 | 内容 |
|---|---|
| direction | open 表示上行，close 表示下行 |
| trip_free | 布尔值。仅接受全程无保护动作的行程 |
| samples | 等周期、按时间排列的全行程数组。每项含 angle、temp、amps、ir、stage，阶段必须依次为 start、cruise、brake |
| coast | 切断驱动时刻起的等周期角度数组，首项对应停止驱动时的位置。至少 3 项，并覆盖振动衰减过程 |

红外样本按最近位置节点分组，电流按最近位置和温度节点分组。所有位置及温度组合必须有有效稳态样本。缺项或越界时拒绝整批更新。重新标定时也要持续提交设备反馈。若运行中启用了红外补偿，对应位置仅更新稳态电流，不将已发生漂移的透射率写入洁净基准。学习结果 `profile` 给出静默时长 quiet_ms、连续稳定确认时长 confirm_ms、静止速度阈值 speed、正常角速度区间 min_speed 至 max_speed 及电流波动阈值 ripple。速度单位为度每秒。

## 设备反馈与指令

`frame` 接收一个完整的反馈对象。上报线程应独立于图像处理和监控查询，持续按标定周期提交。每个设备控制器使用一个有序的反馈源，勿并发发送多路帧。

| 字段 | 内容 |
|---|---|
| seq、sample_time_ms | 严格递增的正整数帧号和设备单调采样时刻毫秒。重连时通过 status 查询已接收序号 |
| angle、temp、amps、ir | 当前门体角度、环境温度、驱动电流及红外通道数组。单位、量程和通道顺序与学习时相同 |
| online | 对象，键为 fingerprint、encoder、beam、edge、estop、lock、speaker、buzzer、temperature、network，每个值为通信正常与否的布尔值 |
| emergency、fire、locked、running | 布尔值，依次表示急停触发、消防联动、实际锁闭及电机运行反馈 |
| edge、overcurrent、upper、lower | 布尔值，依次表示底边遇阻、硬件过流、上限位触发及下限位触发 |

返回 `seq`、`motor`、`volts`、`stage`、`reason`、`lock_cmd`、`supply_allowed`、`valid_for_ms` 与 `alarm`。电机请求可为 open、close 或 stop。锁具请求可为 none、unlock 或 lock。开启和关闭都需要看到运行反馈、目标限位及停机确认。到达目标角度但尚未收到限位信号时，控制器立即停止驱动并等待反馈，超过 lock_ms 后报告 arrival_failed。开启到位时供电许可与电机转动分别表示，收到 stop 必须停止驱动。保护分支根据 reason 区分红外防夹、突发阻力、持续阻力、限位异常、急停及超时等。结束时返回 result 及事件编号 event_id。

设备网关必须核对请求序号、动作方向、有效期和硬件联锁，扣除网络往返时间。响应丢失、格式异常、序号过期、供电许可缺失或有效期耗尽时，设备侧立即停机，禁止沿用上一帧输出。无报文时软件无法主动切断外部供电。紧急人工停机可通过 `stop` 发送空对象，并由现场硬件保持必要的安全联锁。

## 识别与授权

`image` 包含 width、height、channels、pixels、mask、temp。图像宽高分别为 16 至 1024，像素总数至多 524288。channels 为 1 或 3。pixels 采用 Base64 编码的逐行 8 位灰度或 RGB 字节。mask 使用同尺寸的单通道 Base64 字节，背景为 0，指纹区域为 1。temp 为拍摄时的摄氏温度。不得上传带文件头的字节作为 pixels。

- `enroll` 接收 user、level、image。用户编号由 1 至 64 个英文字母、数字、下划线、点或短横线组成。等级 0 禁止操作，1 仅开门，2 允许开关门。重新登记同一编号会替换原模板。`revoke` 接收 user 并移除该人员。撤权将取消该人员待执行的授权，若其任务已经运行则终止任务。网关仍须按周期获取并执行停机结果。
- `clean_begin` 接收 confirmed 布尔值。现场确认清洁后启动。通过认证且质量合格的采集用于建立洁净基准，返回 clean_remaining。该阶段不会下发开关门请求。重启保留进度，status 的 clean_learning、clean_remaining 可用于查询状态。再次主动调用 clean_begin 将清空本次进度。
- `contact` 接收 action，值为 open 或 close。一次物理接触只发送一次请求。门体运行时请求延后。在连续反馈中等待 acquisition 变为 capture，再读取 ticket。
- `verify` 接收 ticket 和 image。票据一次有效。图像不合格时重新发起采集。返回 authenticated、user、decision、alerts、health 和 condition。decision 为 await_frame 表示等待新的反馈帧复核，不能据此直接驱动。匹配阈值更新从下一次认证生效。最高分并列时拒绝授权。
- 非消防工况需要设备已实际解锁。消防联动仍需身份、权限和急停检查，锁闭时先请求联动解锁，超时未收到解锁反馈则终止。关门最后阶段必须收到停机和锁闭反馈才记成功。

## 独立分析

`analyze` 接收 method 及相应字段。所有分析均只返回数值，不写入配置。可在无现场连接时对已经取得的原始采集记录进行离线复核。

| method | 所需字段和结果 |
|---|---|
| image | image 与 min_points。返回 snr、count、contrast、background、temp。额外提交 reference_image、pair_radius 和 pair_angle 时还返回 similarity |
| match | 将 validation 对象内的字段置于请求顶层。返回 base、floor、far_limit 和 adaptive |
| coast | sample_ms、stationary 及 runs。每次仅需 direction 和 coast，返回静默时长及稳定确认参数 |
| motor | max_start_a、max_accel 和 starts。每次包含 ramp_ms、peak_a、accel、stable_after_ms。按相同时间常数至少两次试验，输出符合峰值限制的最小时间常数和稳定窗口 |
| infrared | zones 中每项含 reference、envelope、normal 和 blocked，后两项为正常及遮挡透射率绝对偏差数组。options 中每项含 ir_gain 与 ir_margin。返回各位置均能区分正常与遮挡且平均阈值最小的组合 |
| load | normal_a、impact_a、normal_rate、impact_rate 分别为正常和突发阻力下的电流偏差及其变化率数组。返回 trip_a 和 rise_a_s |
| clean | health、rates 为洁净状态健康指数及下降速率数组。longest_decline 和 longest_spot 为最长连续下降及最长连续局部遮挡误判次数。返回洁净、下降和预警参数 |

## 监控与留存

`status` 查询配置、限位、运行基准、人员数、健康状态和故障。空闲时可用 `check` 执行数据库快速检查。`events` 支持 after 和 limit，默认从上次确认位置后取 100 条，单次最多 500 条。监控端完成持久化后，以 `ack` 提交 through 流水号。只能确认从旧确认位置开始连续读取过的流水，跳页查询不会推进可确认范围。同一流水号可重复确认，确认位置不能回退。指定 after 可回读尚在保留期的记录。服务仅清理超过 180 天且已确认的历史事件。

出入记录包含流水号、毫秒时间戳、人员标识、动作方向、消防标志、起止角度、耗时、结果、健康指数、污染状态和无交互时长。监控同步采用拉取并确认的方式。status 中 authorization_pending 表示已有授权待复核，motor_requested 只表示已下发运动请求，解锁、停机和锁闭等待阶段均为假。声光提示由前端根据 alarm、reason、decision 与 alerts 驱动。
