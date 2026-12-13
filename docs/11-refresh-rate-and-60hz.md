# X7 Pro 刷新率与 60Hz 默认策略

> 【实测】面板模式来自 `modetest -c`：connector 124 DSI-1，mode `280x936 60.14`（竖屏逻辑屏，横屏显示方向 270°）。
> 【参考】节奏算法来自用户提供的 `其他人开源的API-AI对话软件/PenChat-main`（S6/CV1813H 平台的共享内存合成器），本机是 RK3562 + Falcon，不能直接复用其代码，但策略可移植。

## 1. 结论

| 项目 | 值 |
|---|---|
| 面板原生刷新率 | 60.14 Hz（280x936 竖屏） |
| 60Hz 帧预算 | 16 ms |
| 30Hz 帧预算 | 33 ms |
| 默认选择 | **竖屏（height > width）→ 60Hz；横屏 → 30Hz** |
| 显式配置取值 | 只接受 30 / 60，其它值回落默认 |
| 降级规则 | 一帧超过 16 ms 预算就降到 30Hz；升回 60Hz 需要连续稳定在 33 ms 内 |

## 2. PenChat 里 60Hz 是怎么调用的（源码定位）

```cpp
// PenChat-main/native/camera/src/refresh_policy.hpp:7
inline int defaultRate(int width, int height) { return height > width ? 60 : 30; }
inline bool supportedRate(int rate) { return rate == 30 || rate == 60; }
inline int resolveRate(int rate, int width, int height) {
  return supportedRate(rate) ? rate : defaultRate(width, height);
}
inline std::uint32_t periodMs(int rate) { return rate == 60 ? 16u : 33u; }
```

调度器（`PenChat-main/native/compositor/surface.cpp:56,94`）并不"死等"16ms，而是：

1. `pacing.remainingMs(now, refreshRate_)` 算出距下一帧还差多少毫秒；
2. `poll()` 超时取 `min(8ms, remaining)`，既不空转也不把 16ms 四舍五入成 8ms 的倍数；
3. `pacing.due(now, rate)` 为真才提交一帧，然后 `pacing.presented(now)` 记下时间戳——**不排队**，慢帧直接丢，避免帧堆积导致输入延迟；
4. 改刷新率时保留上一帧的 `last_`，不清零，避免瞬间补帧。

配置落盘键为 `ui_refresh_hz`，设置项 key 为 `refresh_rate`（`PenChat-main/native/lvgl-app/src/app.cpp:2366`），UI 上就是「界面刷新率 30Hz / 60Hz」，未配置时按上面的几何默认。

## 3. X7 Pro 的 miniapp 侧怎么用上 60Hz

miniapp 不直接控制 DRM 提交节奏（那是 `/usr/bin/miniapp` 里 Falcon 合成器的事），能控制的是**渲染触发频率**：

1. **默认按 60Hz 跑**：所有动画用 16ms 的 `setInterval` 步进 + `ease-out` 缓动，而不是一次性跳变。`name.vue` 里的 `tween(key, to, ms)` 就是这个实现（16ms/帧、`1-(1-p)^3`）。
2. **降级到 30Hz**：给 tween 加超时保护——单帧耗时 `dt > 20ms`（即掉到 50Hz 以下）累计 3 次就把周期改成 33ms，并在设置里显示「30Hz（已降级）」。
3. **不要堆帧**：tween 用 `clearInterval` 覆盖旧动画，不做队列；这正是 PenChat `Pacing` 的"慢帧丢弃"策略。
4. **引擎侧开关**：`miniapp_cli setRenderConfig {key} {value}` 是现成的运行时渲染配置入口（见 `docs/08-toolchain-and-workflow.md` 的 CLI 表）。键名未在官方文档公开，可用 `miniapp_cli setRenderConfig fps 60` / `vsync 1` 逐个试并在 `/userdata/applog/` 观察是否报错——**未实测，标推断**。
5. **系统层（可选，需 root）**：`modetest -s 124@...` 可重设模式，但 Falcon 已占用 DRM master，改模式会影响整屏，不建议。

## 4. 落地清单

- [x] `name.vue` 的全屏动效统一走 `tween()`（16ms/帧），锁屏解锁淡出、面板上滑、翻页位移都吃这一套；
- [x] 面板位移用 `left` 绝对值 + 缓动，不依赖 `transform` 支持；
- [ ] 设置里加「界面刷新率 60/30」开关，写 `storage`，tween 周期随配置切换（本次未加，代码位置已预留 `tweensPeriod()` 注释）；
- [ ] `setRenderConfig` 键名实测（需真机 + 逐键试）。
