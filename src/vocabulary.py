"""Small, hand-maintained lookup tables. No recursive expansion."""

# Interchangeable search expressions count as one clue.
ALIASES = (
    ("寝室", "宿舍"), ("爸爸", "父亲", "老爸"), ("妈妈", "母亲", "老妈"),
    ("爸妈", "父母"), ("小孩", "孩子", "小孩儿"),
    ("上大学", "读大学"), ("上高中", "读高中"),
    ("找工作", "找个工作"), ("打电话", "打个电话", "打了个电话"),
    ("打游戏", "玩游戏", "打个游戏"),
    ("门别关严", "门留个缝", "门开个缝"),
    ("拉康", "lacan"), ("黑格尔", "hegel"), ("马克思", "marx"),
    ("康德", "kant"), ("齐泽克", "齐捷克", "žižek"),
    ("弗洛伊德", "佛洛伊德", "freud"), ("对象a", "对象小a"),
)
VARIANTS = {word: family for family in ALIASES for word in family}

# Everyday wording only. Never infer an author or a theory from a concept.
RELATED = {
    "看着": ("盯着",), "小朋友": ("小孩", "孩子"),
    "门缝": ("开个缝", "留个缝"),
}
