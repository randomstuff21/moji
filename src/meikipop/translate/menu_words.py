# meikipop/translate/menu_words.py
"""The words that nearly every game and app has in its menus, with their usual English names.

Next to a game every text has to wait for the graphics card, and a small model has little to go by in a single word: it called
常规 "Normal". So the offline translator is only asked for what isn't in here. Only whole labels count, never a part of a text,
and only words that mean the same in every menu."""
import re
import unicodedata

# English | Chinese, simplified and traditional | Japanese | Korean
_WORDS = """
Settings | 设置 設置 设定 設定 | 設定 | 설정
Options | 选项 選項 | オプション | 옵션
General | 常规 常規 通用 一般 | 一般 全般 | 일반
Display | 显示 顯示 | ディスプレイ | 디스플레이
Graphics | 图像 圖像 图形 圖形 | グラフィック グラフィックス | 그래픽
Audio | 音频 音訊 音效设置 | オーディオ | 오디오
Sound | 声音 聲音 | サウンド | 사운드
Music | 音乐 音樂 | 音楽 ミュージック | 음악
Sound Effects | 音效 | 効果音 | 효과음
Voice | 语音 語音 | ボイス | 음성
Volume | 音量 | 音量 | 볼륨
Master Volume | 主音量 | 主音量 マスター音量 全体音量 | 전체 음량 마스터_볼륨
Music Volume | 音乐音量 音樂音量 | BGM音量 音楽音量 | 음악_음량
Mute | 静音 靜音 | ミュート 消音 | 음소거
Language | 语言 語言 | 言語 | 언어
Subtitles | 字幕 | 字幕 | 자막
Controls | 操控 控制 操作设置 操作設定 | 操作 操作設定 | 조작 조작_설정
Keyboard | 键盘 鍵盤 | キーボード | 키보드
Mouse | 鼠标 滑鼠 | マウス | 마우스
Controller | 手柄 控制器 | コントローラー コントローラ | 컨트롤러
Interface | 界面 介面 | インターフェース インターフェイス | 인터페이스
Gameplay | 游戏性 遊戲性 | ゲームプレイ | 게임플레이
Accessibility | 辅助功能 無障礙 | アクセシビリティ | 접근성
Network | 网络 網路 | ネットワーク | 네트워크
Account | 账号 帳號 账户 帳戶 | アカウント | 계정
Privacy | 隐私 隱私 | プライバシー | 개인정보
Notifications | 通知 | 通知 | 알림
Resolution | 分辨率 解析度 | 解像度 | 해상도
Fullscreen | 全屏 全屏幕 全螢幕 | フルスクリーン 全画面 全画面表示 | 전체_화면
Windowed | 窗口化 窗口模式 視窗化 視窗模式 | ウィンドウモード | 창_모드
Borderless | 无边框 無邊框 | ボーダーレス | 테두리_없는_창
Brightness | 亮度 | 明るさ | 밝기
Contrast | 对比度 對比度 | コントラスト | 대비
V-Sync | 垂直同步 | 垂直同期 | 수직_동기화 수직동기화
Frame Rate | 帧率 幀率 帧数 | フレームレート | 프레임_속도
Anti-Aliasing | 抗锯齿 反鋸齒 | アンチエイリアス アンチエイリアシング | 안티앨리어싱 안티에일리어싱
Shadows | 阴影 陰影 | シャドウ | 그림자
Textures | 纹理 紋理 贴图 | テクスチャ | 텍스처
Quality | 质量 品質 画质 畫質 | 品質 画質 | 품질
Low | 低 | 低 | 낮음
Medium | 中 | 中 | 중간
High | 高 | 高 | 높음
Very High | 非常高 | 最高 | 매우_높음
Ultra | 极高 極高 超高 | ウルトラ | 울트라
Custom | 自定义 自訂 | カスタム | 사용자_지정 사용자_설정
Customize | 个性化 | カスタマイズ | 꾸미기
Default | 默认 預設 | デフォルト 初期設定 | 기본값
Standard | 标准 標準 | 標準 | 표준
Automatic | 自动 自動 | 自動 | 자동
Manual | 手动 手動 | 手動 | 수동
On | | オン | 켜기 켜짐
Off | | オフ | 끄기 꺼짐
Enable | 启用 啟用 | 有効 有効にする | 활성화
Disable | 禁用 停用 | 無効 無効にする | 비활성화
Yes | 是 是的 | はい | 예 네
No | 否 不是 | いいえ | 아니요 아니오
OK | 确定 確定 | 決定 | 확인
Cancel | 取消 | キャンセル | 취소
Confirm | 确认 確認 | | 확정
Apply | 应用 套用 | 適用 適用する | 적용
Reset | 重置 重設 | リセット | 초기화 재설정
Restore Defaults | 恢复默认 恢复默认设置 恢復預設 | 初期設定に戻す デフォルトに戻す | 기본값으로_복원
Save | 保存 储存 儲存 | 保存 セーブ | 저장
Load | 读取 讀取 载入 載入 | ロード | 불러오기
Save Game | 保存游戏 儲存遊戲 | ゲームをセーブ | 게임_저장
Load Game | 读取游戏 載入遊戲 | ゲームをロード | 게임_불러오기
Delete | 删除 刪除 | 削除 | 삭제
Edit | 编辑 編輯 | 編集 | 편집
Copy | 复制 複製 | コピー | 복사
Search | 搜索 搜尋 | 検索 | 검색
Sort | 排序 | 並び替え 並べ替え | 정렬
Filter | 筛选 篩選 | フィルター 絞り込み | 필터
Back | 返回 | 戻る もどる | 뒤로 돌아가기
Next | 下一步 下一个 下一頁 | 次へ | 다음
Previous | 上一个 上一頁 上一步 | 前へ | 이전
Close | 關閉 | 閉じる とじる | 닫기
Continue | 继续 繼續 继续游戏 繼續遊戲 | 続ける つづける コンティニュー 続きから つづきから | 계속 계속하기 이어하기
Start | 开始 開始 | スタート 開始 はじめる | 시작 시작하기
On Your Marks | 各就各位 | いちについて 位置について | 제자리에
On Your Marks! | 各就各位! | いちについて! 位置について! | 제자리에!
Ready | 预备 預備 | よーい | 레디
Ready! | 预备! 預備! | よーい! | 레디!
Set! | | | 셋!
Start Game | 开始游戏 開始遊戲 | ゲーム開始 ゲームスタート ゲームを始める | 게임_시작
New Game | 新游戏 新遊戲 开始新游戏 開始新遊戲 | ニューゲーム はじめから 最初から | 새_게임 새로운_게임 새_게임_시작
Resume | 恢复游戏 回到游戏 返回游戏 返回遊戲 | 再開 再開する ゲームに戻る ゲームを再開 | 재개 게임으로_돌아가기
Restart | 重新开始 重新開始 | やり直す リスタート | 다시_시작 재시작
Retry | 重试 重試 | リトライ | 재시도 다시_시도
Pause | 暂停 暫停 | ポーズ 一時停止 | 일시정지 일시_정지
Exit | 退出 离开 離開 | 終了 | 나가기
Quit Game | 退出游戏 退出遊戲 结束游戏 結束遊戲 | ゲームを終了 ゲーム終了 ゲームをやめる | 게임_종료 종료
Main Menu | 主菜单 主選單 | メインメニュー | 메인_메뉴 주_메뉴
Menu | 菜单 選單 | メニュー | 메뉴
Title Screen | 标题画面 標題畫面 | タイトル画面 | 타이틀_화면
Return to Title | 返回标题 返回標題 返回标题画面 | タイトルに戻る タイトルへ戻る | 타이틀로_돌아가기
Help | 帮助 幫助 說明 | ヘルプ | 도움말
Tutorial | 教程 教學 新手教程 | チュートリアル | 튜토리얼
Credits | 制作人员 製作人員 制作名单 | クレジット スタッフロール | 크레딧 제작진
About | 关于 關於 | | 정보
Extras | 附加内容 | エクストラ おまけ | 특전
Gallery | 画廊 畫廊 | ギャラリー | 갤러리
Achievements | 成就 | 実績 | 업적 도전_과제
Trophies | 奖杯 獎盃 | トロフィー | 트로피
Statistics | 统计 統計 统计数据 | 統計 | 통계
Ranking | 排行榜 排名 | ランキング | 랭킹 순위
History | 历史 歷史 历史记录 | 履歴 |
News | 新闻 新聞 | ニュース お知らせ | 새_소식 뉴스
Shop | 商店 | ショップ お店 | 상점
Buy | 购买 購買 | 買う 購入 購入する | 구매 구입
Sell | 出售 卖出 賣出 | 売る 売却 | 판매
Single Player | 单人游戏 單人遊戲 单人 單人 | シングルプレイ シングルプレイヤー ひとりで遊ぶ 一人で遊ぶ | 싱글플레이어 싱글_플레이 싱글플레이 싱글_플레이어
Multiplayer | 多人游戏 多人遊戲 | マルチプレイ マルチプレイヤー | 멀티플레이어 멀티플레이 멀티_플레이
Co-op | 合作模式 | 協力プレイ | 협동_플레이 협동
Online | 在线 在線 线上 線上 | オンライン | 온라인
Offline | 离线 離線 | オフライン | 오프라인
Story Mode | 故事模式 剧情模式 劇情模式 | ストーリーモード | 스토리_모드 이야기_모드
Story | 故事 剧情 劇情 | ストーリー | 스토리 이야기
Game Mode | 游戏模式 遊戲模式 | ゲームモード | 게임_모드
Difficulty | 难度 難度 | 難易度 | 난이도
Easy | 简单 簡單 | イージー かんたん | 쉬움
Normal | 普通 | ノーマル ふつう | 보통
Hard | 困难 困難 | ハード むずかしい | 어려움
Players | 玩家 | プレイヤー | 플레이어
Friends | 好友 | フレンド | 친구
Chat | 聊天 | チャット | 채팅
Chapter | 章节 章節 | チャプター | 챕터
Mission | 任务 任務 | ミッション 任務 | 임무 미션
Quests | 支线任务 | クエスト | 퀘스트
Map | 地图 地圖 | マップ 地図 | 지도 맵
World Map | 世界地图 世界地圖 | ワールドマップ 世界地図 | 세계_지도 월드맵
Items | 道具 物品 | アイテム 道具 どうぐ | 아이템
Inventory | 背包 物品栏 物品欄 | インベントリ 持ち物 もちもの | 인벤토리 소지품
Equipment | 装备 裝備 | 装備 そうび | 장비
Weapons | 武器 | 武器 | 무기
Skills | 技能 | スキル | 스킬
Magic | 魔法 | 魔法 まほう | 마법
Status | 状态 狀態 | ステータス | 상태 능력치
Party | 队伍 隊伍 | パーティ パーティー | 파티
Characters | 角色 人物 | キャラクター | 캐릭터
Level | 等级 等級 | レベル | 레벨
Attack | 攻击 攻擊 | 攻撃 こうげき | 공격
Defense | 防御 防禦 | 防御 ぼうぎょ | 방어
Run Away | 逃跑 | 逃げる にげる | 도망치기
Downloads | 下载 下載 | ダウンロード | 다운로드
Update | 更新 | アップデート 更新 | 업데이트
Details | 详情 詳情 详细信息 | 詳細 | 자세히 상세_정보
Advanced | 高级 進階 高级设置 | 詳細設定 | 고급
Other | 其他 | その他 | 기타
Loading... | 加载中 載入中 读取中 | ロード中 読み込み中 NowLoading | 로딩_중 불러오는_중
"""


def _read():
    tables = {"zh": {}, "ja": {}, "ko": {}}
    for line in _WORDS.strip().splitlines():
        english, *columns = (part.strip() for part in line.split("|"))
        for table, words in zip(tables.values(), columns):
            for word in words.split():
                table.setdefault(word.replace("_", ""), english)
    return tables


_TABLES = _read()


def translation(text: str, source: str, target: str) -> str:
    """The English name of this label, or "" if it isn't one of these words. `source` may be "auto"."""
    if target != "en":
        return ""
    label = unicodedata.normalize("NFKC", text)
    word, end = re.fullmatch(r"(.*?)\s*(\.{2,}|:|)\s*", label.replace("…", "..."), re.DOTALL).groups()
    word = word.replace(" ", "")
    tables = [_TABLES[source]] if source in _TABLES else _TABLES.values() if source == "auto" else ()
    found = {table[word] for table in tables if word in table}
    if len(found) != 1:
        return ""  # it means something else in another language
    english = found.pop()
    return english if end and english.endswith("...") else english + ("..." if end.startswith("..") else end)
