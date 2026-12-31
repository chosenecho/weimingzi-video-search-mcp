# 未明子视频出处检索 MCP

只记得一个故事、一句大意，也可以让 AI 从[未明子资料档案库](https://github.com/chosenecho/weimingzi_archive)的校对稿里找视频，给出原链接、分集、上传日期和前后文。

## 一句话配置

复制下面这句话，发给你正在用的 AI：

```text
请帮我在当前客户端添加未明子视频出处检索 MCP（名称 weimingzi-search，地址 https://mcp.aivmz.dpdns.org/mcp，使用 Streamable HTTP，无需认证），保留其他配置，添加后帮我确认能否正常检索。
```

如果 AI 没有修改客户端设置的权限，按下面的步骤手动添加即可。

## 手动配置

1. 在支持远程 MCP 的 AI 客户端里，选择「添加 MCP 服务」。
2. 传输方式选 **Streamable HTTP**，认证选 **无**，粘贴下面的地址并保存。

   ```text
   https://mcp.aivmz.dpdns.org/mcp
   ```

3. 回到聊天窗口，用自己的话提问。

服务免费，无需注册或下载资料。把地址填在 AI 客户端里即可，不用在浏览器里打开。

## 可以这样问

> 我记得未明子说过，玩游戏越输越想接着打，可真想赢又得像上班一样。是哪期？给个链接，想看看他当时怎么说的。

[《打 MOBA 游戏越输越要打，背后的意识形态》](https://www.bilibili.com/video/BV1Hr4y1b7f8) · 2022 年 5 月 13 日

> 他有次让住寝室的人试试，门别关严再玩电脑，就会觉得有人看着。这个例子在哪个视频里？帮我找一下原话。

[《齐泽克：物在凝视主体；这是怎么一回事？》](https://www.bilibili.com/video/BV1TK4y1W7fY) · 2021 年 1 月 10 日 · 校对稿第 17 段

> 他是不是讲过一个小孩，天天说想奶奶，结果奶奶一回来就找她要手机玩？想找原视频，什么时候发的啊？

[《要把律令铺设在精神位面——如何引导淘气的孩子》](https://www.bilibili.com/video/BV19W4y1q7h9) · 2022 年 9 月 1 日 · 校对稿第 14 段

---

需要手动配置时，可参考 [通用 JSON](client.json) 或 [DeepSeek Harness 配置](weimingzi.patch.yml)。

检索词会发到服务端，返回的原文片段会交给你使用的 AI 模型。引用前请核对原视频，上传日期可能与录制日期不同。

[部署说明](deploy/README.md) · [代码许可](LICENSE) · [资料权利说明](CONTENT-RIGHTS.md)
