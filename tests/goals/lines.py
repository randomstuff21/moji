"""The fixed set of lines for the accuracy score. Every group is drawn as one picture (accuracy.py), read by the OCR and
translated by the real offline translator.

Each line has the text and what its translation must say: patterns that all have to be found (capital letters don't
matter). A pattern that starts with "!" must not be found. They accept every good translation that we could think of,
not one exact wording. If a good translation is refused, a pattern may get another right word. Never remove a line or
accept a wrong meaning, and explain such a change in GOALS.md, because scores before and after can't be compared."""

# (language, picture, "screen": all visible at once / "talk": one after another, lines)
GROUPS = [
    ("ja", "game", "screen", [
        ("はじめから", ["new game|start (over|new)|beginning|start from"]), ("つづきから", ["continue|resume"]),
        ("環境設定", ["setting|option|preference|config"]), ("おまけ", ["extra|bonus|special"]), ("終わる", ["quit|exit|end|finish"])]),
    ("ja", "game", "screen", [
        ("武器", ["weapon"]), ("防具", ["armou?r|protective|gear"]), ("はずす", ["unequip|remove|take off|detach"]),
        ("最強装備", ["best|strongest|ultimate|optim|most powerful", "equip|gear"]), ("会心率", ["crit"])]),
    ("ja", "game", "screen", [
        ("敵全体に火属性の中ダメージを与え、３ターンの間、防御力を下げる。", ["all (enem|foe)|every enemy", "fire", "(3|three)[- ]turn", "def|armou?r",
                                                      "lower|reduc|decreas"])]),
    ("ja", "game", "screen", [("本当に村を出ますか？", ["leav|exit|depart", "village"]), ("やめる", ["cancel|no|stop|quit|back|stay"])]),
    ("ja", "game", "screen", [
        ("セーブデータを選んでください", ["select|choose|pick", "sav"]), ("上書きしますか？", ["overwrit|replace"]),
        ("空き", ["empty|vacant|free|available|open|unused"]), ("削除", ["delet|remov|eras"]), ("もどる", ["back|return"])]),
    ("ja", "game", "screen", [
        ("自動戦闘", ["auto", "battle|combat|fight"]), ("逃げる", ["run|flee|escape|retreat"]), ("身を守る", ["defend|guard|protect|defen[cs]e"]),
        ("必殺技", ["special|ultimate|finish|signature|killer|deadly"]),
        ("通常攻撃が当たるたびに、３０％の確率で相手を毒状態にする。", ["(normal|basic|regular|standard) (attack|hit)", "30 ?(%|percent)", "poison"])]),
    ("ja", "game", "talk", [
        ("北の塔の扉は固く閉ざされている。", ["north", "tower", "clos|shut|seal|lock"]), ("鍵は町長が持っているはずだ。", ["key", "mayor|chief|town"]),
        ("金貨を５０枚手に入れた！", ["50|fifty", "gold|coin", "got|obtain|receiv|acquir|found|earn|gain|collect"]),
        ("仲間が全員倒れてしまった……", ["all|every|entire|whole", "fall|fell|down|defeat|collaps|lost"])]),
    ("ja", "story", "talk", [
        ("「ねえ、昨日さくらと会ったんだって？」", ["met|meet|saw|seeing|see ", "sakura", "yesterday"]),
        ("「うん。元気そうだったよ」", ["yeah|yes|yep|mm|uh-huh", "well|good|fine|energetic|great|healthy|spirits"]),
        ("「……私のこと、何か言ってた？」", ["say|said|mention", "about me|of me"]),
        ("「別に。ただ、もう怒ってないってさ」", ["not|n't", "angry|mad|upset"]), ("「そっか……よかった」", ["glad|good|great|relie|thank"])]),
    ("ja", "story", "talk", [
        ("彼は返事をせず、濡れた傘を畳むと、黙って奥の席に腰を下ろした。", ["without|didn't|did not|no (reply|answer)|not (reply|answer)", "umbrella", "sat|seat",
                                                  "silen|quiet|without (a|saying a|another) word"]),
        ("「皿洗い、手伝おうか？」", ["help|hand", "dish"]), ("「いいよ、そんなの。俺がやっとくから」", ["i'll|i will|i can|i've got|let me|leave it"]),
        ("「お前にだけは言われたくない」", ["you", "last person|don't want|not want|anyone but|of all people|not from|wouldn't want|any(one|body) (else )?but"])]),
    ("ja", "story", "talk", [
        ("「先輩、まだ残ってたんですか」", ["still"]), ("「ああ、明日の発表の準備が終わらなくてな」", ["tomorrow", "presentation|announcement", "prepar|ready"]),
        ("「手伝います。二人でやれば早いですよ」", ["help", "two|together|both", "fast|quick|soon|speed"]),
        ("「悪いな。今度おごるよ」", ["next time|later|sometime|soon|another time", "treat|buy|on me|pay|my treat"]), ("「約束ですからね」", ["promise"])]),
    ("ja", "story", "talk", [
        ("雨はいつの間にか止んでいて、窓の外では虫が鳴き始めていた。", ["rain", "stop|ceas|let up|ended", "window|outside", "insect|cricket|bug|cicada"]),
        ("「どうせ私のことなんて、誰も覚えてないよ」", ["no ?(one|body)", "remember"]),
        ("「そんなわけないだろ」", ["not true|no way|of course|can't be|nonsense|isn't (true|the case)|impossible|ridiculous|not the case|that's not"])]),
    ("ja", "subtitle", "talk", [
        ("部長、例の件ですが", ["matter|about (that|the)|regarding|issue|case"]), ("ああ、どうなった？", ["how|what", "go|happen|turn|became|become|status|result"]),
        ("先方に断られました", ["reject|refus|turned (us|it|me|down)|declin|said no"]), ("まさか、あいつが裏切るなんて", ["betray|traitor|turn on"]),
        ("証拠なら、ここにある", ["evidence|proof", "here"])]),
    ("ja", "subtitle", "talk", [
        ("もう遅いし、そろそろ帰るね", ["late", "go|head|leav|home"]), ("お邪魔しました", ["thank|sorry|excuse|intrud|imposi|visit"]),
        ("急いで！電車が来ちゃう", ["hurry|quick|rush", "train"])]),
    ("ja", "subtitle", "talk", [
        ("犯人は左利きだ", ["culprit|criminal|killer|perp|suspect|offender|murderer", "left"]), ("どうしてわかる？", ["how|why|what makes"]),
        ("傷の向きを見れば一目瞭然だ", ["wound|injur|scar|cut|gash", "direction|angle|way|orient",
                             "obvious|clear|glance|evident|plain|tell"]),
        ("さすがだな", ["impress|as expected|amaz|great|brilliant|nice|well done|good|you're something|that's you|sharp"]),
        ("いただきます", ["eat|food|meal|dig in|itadakimasu|thank"])]),
    ("ja", "web", "screen", [
        ("送料無料は5,000円以上のご注文から", ["free", "shipping|delivery", "5,?000", "over|or more|more than|above|least|from|minimum"]),
        ("在庫わずか", ["stock|few|left|limited|running low|low", "!no stock|out of stock"]),
        ("退会をご希望の方はこちら", ["cancel|withdraw|unsubscrib|leav|delet|clos|terminat|quit", "here"])]),
    ("ja", "web", "screen", [
        ("国内線の欠航相次ぐ　大雪の影響で", ["domestic", "cancel", "snow"]),
        ("気象庁は、二十三日の夜から二十四日の朝にかけて、北日本の日本海側を中心にさらに雪が強まる見込みだとして、交通への影響に警戒するよう呼びかけている。",
         ["meteorolog|weather", "23", "24", "snow", "traffic|transport|travel"])]),
    ("ja", "web", "screen", [
        ("カートに入れる", ["cart|basket|bag"]), ("ただいま混み合っております。しばらくしてから再度お試しください。", ["busy|crowd|congest|traffic|high (demand|volume)",
                                                                            "try again|again later|retry"]),
        ("口コミを見る", ["review|word of mouth|testimonial|rating"]), ("値下げしました", ["price|reduc|lower|discount|mark"])]),
    ("ja", "manga", "talk", [
        ("待ってくれ", ["wait|hold on"]), ("お前が犯人だったのか", ["culprit|criminal|killer|did it|one behind|perp|murderer|behind it", "you"]),
        ("もう逃げられないぞ", ["escape|run|get away|flee", "no|n't|can't|nowhere"])]),
    ("ja", "manga", "talk", [
        ("腹が減ったな", ["hungry|starv"]), ("遅刻しちゃう", ["late"]), ("おはよう、いい天気だね", ["morning", "weather|day"]), ("絶対に負けない", ["lose|lost|defeat|beat", "n't|not|never"])]),
    ("ja", "manga", "talk", [
        ("その手を離せ", ["let go|release|hand off|hands off|remove"]), ("先生には内緒だよ", ["secret|don't tell|between us|not tell", "teacher|sensei|professor|doctor"]),
        ("何を隠しているんだ", ["hid", "what"]), ("一緒に帰ろう", ["home|go back|return|leave", "together|let's|with"])]),
    ("zh", "game", "screen", [
        ("背包", ["bag|inventory|backpack|pack"]), ("图鉴", ["codex|collect|handbook|catalog|gallery|encyclop|illustrat|compend|index|guide|album"]),
        ("邮件", ["mail|message"]), ("签到", ["check|sign|attendance"]), ("暴击率提升12%，持续8秒，冷却时间20秒。", ["crit", "12 ?%", "8[- ]?s", "20[- ]?s", "cool|cd"])]),
    ("zh", "game", "screen", [
        ("体力不足，无法出战", ["stamina|energy|strength|hp|health", "not enough|insufficient|low|lack", "can't|cannot|unable|not"]),
        ("领取奖励", ["claim|collect|receiv|get|redeem", "reward"]), ("一键强化", ["enhanc|upgrad|strengthen|boost|power"]),
        ("该角色已满级", ["max|full|highest", "level|lv|rank"])]),
    ("zh", "story", "talk", [
        ("你怎么才来？", ["late|only|long|just|now|finally|took you"]), ("路上堵车了。", ["traffic|jam|congest"]),
        ("算了，菜都凉了，我去热一下。", ["cold|cool", "heat|warm"]), ("不用麻烦了，我不饿。", ["not hungry|n't hungry", "bother|trouble|need|no|fine"])]),
    ("zh", "story", "talk", [
        ("你昨天说的话，还算数吗？", ["yesterday", "still|stand|count|mean|valid|hold|promise"]),
        ("当然算数，我什么时候骗过你？", ["of course|certainly|sure", "lie|lied|deceiv|cheat|trick|fool"]), ("那就好，我还以为你忘了。", ["good|glad|relie", "forg[eo]t"])]),
    ("zh", "subtitle", "talk", [
        ("这事儿没那么简单。", ["simple|easy|straightforward", "not|n't"]),
        ("你别跟我来这套。", ["don't|stop|not|quit|cut"]), ("师父，弟子知错了。", ["wrong|mistake|fault|sorry|err"])]),
    ("zh", "subtitle", "talk", [
        ("今晚有暴雨，早点回家。", ["tonight|this evening|evening", "rain|storm", "home", "early|soon"]), ("我把钥匙落在车里了。", ["key", "car"]),
        ("你敢再说一遍？", ["again|repeat|one more", "dare|say"]), ("别担心，一切有我。", ["worr", "i'm|i've|i'll|me|i am|i have|i will|handle"])]),
    ("zh", "web", "screen", [
        ("满300减50，限时三天", ["50", "300", "three|3", "day"]), ("点击展开全文", ["click|tap", "full|more|expand|entire|whole"]),
        ("该用户已注销", ["delet|clos|deactivat|cancel|log(ged)? ?out|deregister|unregister|account", "!log(ged)? ?out"])]),
    ("zh", "web", "screen", [
        ("商品已下架", ["product|item|goods|listing", "remov|unavail|no longer|delist|off|discontinu|taken down"]),
        ("专家提醒，近期气温骤降，老年人应减少清晨外出。", ["expert", "temperature|cold", "elder|older|senior|aged", "morning"])]),
    ("zh", "manga", "talk", [
        ("快跑", ["run|hurry"]), ("他已经不在这里了", ["he|him", "no longer|not|n't|gone|left"]), ("我相信你", ["believe|trust"]), ("危险，快离开", ["danger", "leave|get out|get away|go|move"])]),
    ("ko", "game", "screen", [
        ("가방", ["bag|inventory|backpack"]), ("강화", ["enhanc|upgrad|strengthen|reinforc|power"]), ("출석 체크", ["attendance|check|daily"]),
        ("재료가 부족합니다.", ["material|ingredient|resource", "not enough|insufficient|lack|short|need more|don't have"]),
        ("적 처치 시 5초 동안 이동 속도가 20% 증가합니다.", ["enem|kill|defeat", "speed", "20 ?%", "5 ?s|five s|5-s"])]),
    ("ko", "game", "screen", [
        ("퀘스트를 포기하시겠습니까?", ["quest", "abandon|give up|cancel|forfeit|drop|quit"]),
        ("이미 장착 중인 아이템입니다.", ["already|currently", "equip"]), ("치명타 확률", ["crit"]),
        ("도감", ["codex|collect|handbook|catalog|gallery|encyclop|illustrat|compend|index|guide|album|dex|book"])]),
    ("ko", "story", "talk", [
        ("언니, 어제 왜 전화 안 받았어?", ["yesterday", "phone|call|answer|pick up", "why"]), ("미안, 일찍 잠들었어.", ["sorry", "asleep|sleep|bed", "early"]),
        ("걱정했잖아.", ["worr"]), ("걔는 눈치가 없어도 너무 없어.", ["clue|obliv|tact|dense|sense|read|notice|hint|aware|percept", "!\\bdogs?\\b"])]),
    ("ko", "story", "talk", [
        ("선배, 혹시 화났어요?", ["angry|mad|upset"]), ("아니, 그냥 좀 피곤해서 그래.", ["tired|exhaust", "no"]),
        ("다행이다. 저 때문인 줄 알았어요.", ["relie|glad|good|thank|phew", "because of me|my fault|about me|me"])]),
    ("ko", "subtitle", "talk", [
        ("형사님, 저 진짜 아니에요.", ["not|n't", "me|i |it"]), ("그럼 그 시간에 어디 있었는데?", ["where", "time|then"]),
        ("집에 있었어요. 혼자서요.", ["home|house", "alone|myself"])]),
    ("ko", "subtitle", "talk", [
        ("문 열어, 지금 당장!", ["open", "door", "now|immediately|right away"]), ("비가 그치면 출발하자.", ["rain", "stop|let up|ends", "go|leave|depart|start|head|set (off|out)"]),
        ("그 사람 말을 믿지 마.", ["don't|not|never", "believe|trust"]), ("열쇠를 잃어버렸어.", ["key", "lost|lose"])]),
    ("ko", "web", "screen", [
        ("오늘 주문하면 내일 도착", ["today", "tomorrow", "arriv|deliver"]), ("로그인이 필요한 서비스입니다", ["log ?in|sign ?in", "requir|need|must"])]),
    ("ko", "web", "screen", [
        ("품절된 상품입니다", ["sold out|out of stock"]), ("비밀번호를 잊으셨나요?", ["forg[eo]t", "password"]),
        ("배송비 별도", ["shipping|delivery", "separate|not included|extra|exclud|additional"])]),
]
COUNT = sum(len(lines) for *_, lines in GROUPS)
