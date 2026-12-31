# 未明子视频出处检索 MCP

只记得一个故事、一句大意，也可以让 AI 从[未明子资料档案库](https://github.com/chosenecho/weimingzi_archive)的校对稿里找视频，给出原链接、分集、上传日期和前后文。

## 怎么用

1. 在支持远程 MCP 的 AI 客户端里，选择「添加 MCP 服务」。
2. 传输方式选 **Streamable HTTP**，认证选 **无**，粘贴下面的地址并保存。

   ```text
   https://mcp.aivmz.dpdns.org/mcp
   ```

3. 回到聊天窗口，用自己的话提问。

> 我记得他讲过，宿舍门开条缝，再打游戏就觉得有人盯着。这是哪一期？帮我查校对稿，给我链接和前后文。

服务免费，无需注册或下载资料。这个地址要填在客户端里，直接用浏览器打开会显示 405。需要手动配置时，可参考 [通用 JSON](client.json) 或 [DeepSeek Harness 配置](weimingzi.patch.yml)。

检索词会发到服务端，返回的原文片段会交给你使用的 AI 模型。引用前请核对原视频，上传日期可能与录制日期不同。

[部署说明](deploy/README.md) · [代码许可](LICENSE) · [资料权利说明](CONTENT-RIGHTS.md)
