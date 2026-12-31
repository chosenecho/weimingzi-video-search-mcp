"""Small, hand-maintained lookup tables. No recursive expansion."""

# Interchangeable search expressions count as one clue.
ALIASES = (
    ("寝室", "宿舍"), ("爸爸", "父亲"), ("妈妈", "母亲"),
    ("小孩", "孩子"), ("打游戏", "玩游戏"),
    ("门别关严", "门留个缝", "门开个缝"),
    ("拉康", "lacan"), ("黑格尔", "hegel"), ("马克思", "marx"),
    ("康德", "kant"), ("齐泽克", "齐捷克", "žižek"),
    ("弗洛伊德", "佛洛伊德", "freud"), ("对象a", "对象小a"),
)
VARIANTS = {word: family for family in ALIASES for word in family}

# Ranking hints only. Neither table can qualify a video or count as a hit.
RELATED = {
    "玩电脑": ("打游戏", "玩游戏"), "看着": ("盯着", "凝视"),
    "上班": ("工作", "打工"), "打工": ("上班", "工作"),
    "读书": ("看书",), "小朋友": ("小孩", "孩子"),
    "门缝": ("开个缝", "开一点点"),
}
TOPICS = {
    "凝视": ("拉康", "对象a", "对象小a"),
    "异化": ("马克思", "劳动"), "剩余价值": ("马克思", "劳动"),
    "大他者": ("拉康", "符号秩序"), "无意识": ("弗洛伊德", "精神分析"),
}
