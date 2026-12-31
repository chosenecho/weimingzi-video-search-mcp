"""MCP tool schemas and JSON-RPC dispatcher."""
import inspect
import json
import sqlite3

from search import get_context, keyword_groups, search_videos

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
TOOLS = {"search_videos": search_videos, "get_context": get_context}
GLOBAL_LIMIT = 3
STOP = "本题全库检索已结束。只可核实已有明确候选（带video_id）；否则立即作答：未确认，追问一个区分细节。"
REPHRASE = "无贴切候选时保留1至2条独特线索，只改其余词，用synonyms补可互换的说法，勿全换或只换序。"
EVIDENCE = "须有原文支持关键区别、因果或特殊情节才能确认。仅主题相似就标相关并指出缺证，勿用“大概率就是”推荐。"


class QuestionBudget:
    """For hosts that start a fresh server for each user question only."""
    def __init__(self):
        self.used = 0
        self.strong = set()
        self.scoped = set()
        self.opened = set()

    def observe(self, keywords, videos, synonyms=None):
        _, group = keyword_groups(keywords, synonyms)
        for video in videos:
            for match in video["matches"]:
                hits = {group[w.casefold()] for w in match["keywords"]}
                if len(hits) >= 2 and len(hits) * 2 > len(set(group.values())):
                    self.strong.add(video["video_id"])

    def verification(self, fn, args):
        history = self.scoped if fn is search_videos else self.opened
        key = json.dumps(args, sort_keys=True)
        vid = args.get("video_id")
        limit = 3 if isinstance(vid, str) and vid in self.strong else 2
        return history, key, key not in history and len(history) < limit


def number(lo, hi, default):
    return dict(type="integer", minimum=lo, maximum=hi, default=default)


def tool(name, description, required, **properties):
    return dict(name=name, description=description,
                inputSchema=dict(type="object", properties=properties,
                                 required=required, additionalProperties=False))


DATE = dict(type="string", format="date")
SCHEMAS = [
    tool("search_videos",
         "用户回忆故事、观点或例子时，优先查未明子视频出处。即使熟悉典故也要查稿核实，不能只解释概念。"
         "先搜2至4个独立短词，多词至少命中两条线索。口语、转述易与原文不同，优先用synonyms补充常见说法。"
         "每次看结果再决定下一步。全库剩余次数为0时禁止无video_id搜索。"
         "只核实最可信的一两期。勿拼接不同视频。证据足够即答。" + EVIDENCE,
         ["keywords"], keywords=dict(type="array", description="每项一个核心短词，按连续原文匹配。", minItems=1, maxItems=8,
                                     items=dict(type="string", minLength=1, maxLength=64)),
         synonyms=dict(type="object", description='每个易变词可补1至2个在原句中能替换它的说法，如 {"摔倒":["跌倒","摔跤"]}。相关但不同的事物或动作不可混入。',
                       additionalProperties=dict(anyOf=[dict(type="string"), dict(type="array", items=dict(type="string"))])),
         video_id=dict(type="string", minLength=1, description="可选。原样传入含分P的候选ID，仅搜该稿，任一词即可命中，limit控制段落数。"),
         date_from=DATE, date_to=DATE, limit=dict(number(1, 10, 5), description="全库最多5条，视频内最多10段。"),
         offset=dict(number(0, 10**7, 0), description="仅全库翻页时传上次的next_offset，保持原词、近义词和日期。")),
    tool("get_context", "摘录已对上关键情节时直接展开该段。保留目标段全文，含邻段预算1200字，truncated表示省略邻段，可换段号续读。只知主题相符时优先用search_videos传video_id定位，避免逐篇展开。核对具体情节再给标题、日期、链接和段号。区分相似观点与确切出处，证据足够就停止检索。勿编造时间戳。completed_with_failures 表示处理有失败。",
         ["video_id", "paragraph"], video_id=dict(type="string"),
         paragraph=dict(type="integer", minimum=1), before=number(0, 8, 2), after=number(0, 8, 2)),
]


def search_hint(keywords, total, video_id=None, next_offset=None):
    if video_id is not None:
        return "选最贴合的一段用get_context核对，证据足够就作答。" if total else "本期无匹配。另有可信候选可换一篇，否则说明未确认并追问。"
    if any(" " in k.strip() and any("\u4e00" <= ch <= "\u9fff" for ch in k) for k in keywords):
        return "含空格的词按整串匹配。若要组合多个中文词，请拆成数组中的独立项。"
    if not total:
        return "无候选。" + REPHRASE + "连续两次无进展就停止并追问。"
    hint = ("情节吻合就跳过补搜，用get_context核对。标题贴切但段落对象不符或缺细节时，"
            "可用video_id在该稿搜遗漏的对象或动作，别仅凭一段排除整期。")
    if next_offset is not None:
        hint += "本页无合适视频且方向可信才考虑原词翻页。"
    return hint + REPHRASE + "两次无进展就追问，勿逐篇核实。"


def handle(db, req, budget=None):
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
        return dict(jsonrpc="2.0", id=None, error=dict(code=-32600, message="Invalid Request"))
    if "id" not in req:
        return None
    reply = dict(jsonrpc="2.0", id=req["id"])
    method, params = req["method"], req.get("params", {})
    try:
        if not isinstance(params, dict):
            raise ValueError()
        if method == "initialize":
            version = params["protocolVersion"]
            result = dict(protocolVersion=version if version in VERSIONS else VERSIONS[0],
                          capabilities={"tools": {}}, serverInfo=dict(name="weimingzi-search", version="0.1.0"))
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = dict(tools=SCHEMAS)
        elif method == "tools/call":
            fn = TOOLS[params["name"]]
            args = params.get("arguments", {})
            inspect.signature(fn).bind(db, **args)
            try:
                limited = budget is not None and fn is search_videos and args.get("video_id") is None
                if budget and not limited:
                    history, key, allowed = budget.verification(fn, args)
                if limited and budget.used >= GLOBAL_LIMIT:
                    data = dict(global_remaining=0, hint="已拦截，不会返回新结果。停止全库重试，直接根据已有证据回答或追问。", search_stopped=True)
                elif budget and not limited and not allowed:
                    data = dict(hint="重复或超出核实次数。停止试查，依据已有原文作答，证据不足就追问。", verification_stopped=True)
                else:
                    data = fn(db, **args)
                    if budget:
                        if not limited:
                            history.add(key)
                        if fn is search_videos:
                            budget.observe(args["keywords"], data["results"], args.get("synonyms"))
                    if fn is get_context:
                        data = {"hint": EVIDENCE + "证据不足说未确认。勿把用户补述当原文，勿据局部断言全片没有。", **data}
                if fn is search_videos and "total" in data:
                    hint = search_hint(args["keywords"], data["total"], args.get("video_id"),
                                       data.get("next_offset"))
                    if data["total"] and not data["results"]:
                        hint = "已无更多候选。"
                    if any("related_passage" in v for v in data["results"]):
                        hint = "related_passage 是标题相关稿中的近似线索，若符合情节请用 get_context 核实。"+hint
                    if limited:
                        budget.used += 1
                        data = {"global_remaining": GLOBAL_LIMIT - budget.used, **data}
                        if budget.used == GLOBAL_LIMIT:
                            data.pop("next_offset", None)
                            hint = STOP
                        elif budget.used == GLOBAL_LIMIT - 1:
                            hint = "全库仅剩一次。连续无进展就停止并追问；有新线索才继续。" + hint
                    data = {"hint": hint, **data}
                if budget and not limited and budget.used >= GLOBAL_LIMIT:
                    data = {"global_remaining": 0, **data}
                    data["hint"] = "全库已结束，勿再全库搜索。" + data["hint"]
                result = dict(content=[dict(type="text", text=json.dumps(data, ensure_ascii=False, separators=(",", ":")))])
            except ValueError as exc:
                result = dict(isError=True, content=[dict(type="text", text=str(exc))])
        else:
            return dict(reply, error=dict(code=-32601, message="Method not found"))
        return dict(reply, result=result)
    except (KeyError, TypeError, ValueError):
        return dict(reply, error=dict(code=-32602, message="Invalid params"))
    except sqlite3.Error:
        return dict(reply, error=dict(code=-32603, message="Index read failed"))
