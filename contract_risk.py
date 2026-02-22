"""
OPENCLAW SMC - 合約交易風險管理模組 (進攻型)

核心理念：
  - SMC 信號確認後果斷開倉，不猶豫
  - 結構性緊止損 → 最大化 RR 比
  - 合約槓桿放大收益，止損保護本金
  - 分批止盈：保住利潤的同時讓利潤奔跑
  - 追蹤止損：價格往有利方向走就鎖住利潤
"""
from dataclasses import dataclass, field
from typing import Optional, List, Dict
import math


# ============================================================
# 合約交易配置
# ============================================================

@dataclass
class ContractConfig:
    """合約交易專用配置 — 極限進攻模式"""

    # --- 槓桿 ---
    leverage: int = 50                  # 默認 50x（全力壓）
    max_leverage: int = 75              # 最大 75x
    auto_leverage: bool = True          # 根據信心度動態

    # --- 倉位 ---
    risk_per_trade_pct: float = 0.05    # 單筆風險佔帳戶 5%
    max_risk_per_trade_pct: float = 0.08  # 絕對上限 8%（Paper 模式收集數據用）
    max_concurrent_positions: int = 5   # 最多同時 5 個倉位

    # --- RR 目標 ---
    min_rr_ratio: float = 2.0          # 最低 1:2 就開（收集更多數據）
    target_rr_ratio: float = 10.0      # 目標 1:10
    aggressive_rr_ratio: float = 15.0  # 高信心度追 1:15

    # --- 止損 ---
    sl_buffer_pct: float = 0.0005      # 止損緩衝 0.05%（極緊）
    max_sl_pct: float = 0.012          # 最大止損 1.2%
    use_structural_sl: bool = True     # 結構性止損

    # --- 止盈策略 ---
    tp_strategy: str = 'max_runner'    # 最大利潤奔跑模式

    # 極限分批：前面只平一點點，讓大部分倉位跑到底
    partial_tp_levels: list = None

    # --- 追蹤止損 ---
    use_trailing_stop: bool = True
    trailing_activation_rr: float = 1.5   # RR 1:1.5 就啟動追蹤（更早鎖利）
    trailing_distance_pct: float = 0.003  # 追蹤距離 0.3%（更緊跟）

    # --- 信心度 → 槓桿映射 ---
    confidence_leverage_map: dict = None

    def __post_init__(self):
        if self.partial_tp_levels is None:
            self.partial_tp_levels = [
                # 極限模式：盡量少平，讓利潤跑
                {'rr': 2.0, 'close_pct': 0.15, 'label': 'TP1 保本'},
                {'rr': 5.0, 'close_pct': 0.20, 'label': 'TP2 鎖利'},
                {'rr': 10.0, 'close_pct': 0.30, 'label': 'TP3 主攻'},
                {'rr': 15.0, 'close_pct': 0.35, 'label': 'TP4 大動脈'},
            ]

        if self.confidence_leverage_map is None:
            self.confidence_leverage_map = {
                # 信心度 → 槓桿倍數（全面上調）
                0.90: 75,   # 極高信心 → 75x 全押
                0.80: 50,   # 高信心 → 50x
                0.70: 35,   # 中高信心 → 35x
                0.60: 20,   # 中等信心 → 20x
                0.50: 10,   # 低信心 → 10x（也做，收集數據）
            }


@dataclass
class ContractRiskParams:
    """合約交易風險參數（完整版）"""
    # 基本
    action: str                    # 'buy' / 'sell'
    entry_price: float
    stop_loss: float
    take_profit: float             # 最終目標
    rr_ratio: float

    # 合約特有
    leverage: int
    margin_required: float         # 所需保證金
    position_size_usd: float       # 倉位大小 (USD)
    position_size_coin: float      # 倉位大小 (幣數)
    risk_amount_usd: float         # 風險金額 (USD)
    potential_profit_usd: float    # 潛在利潤 (USD)
    liquidation_price: float       # 預估強平價

    # 分批止盈
    tp_levels: List[Dict]          # [{price, close_pct, label}, ...]

    # 追蹤止損
    trailing_stop: Optional[Dict] = None  # {activation_price, distance_pct}

    # 止損類型
    sl_type: str = 'structural'    # 'structural', 'ob_boundary', 'swing'

    def format_notification(self) -> str:
        """生成推播通知格式"""
        direction_emoji = "🟢" if self.action == 'buy' else "🔴"
        direction_text = "LONG 做多" if self.action == 'buy' else "SHORT 做空"

        # 計算止損和止盈百分比
        sl_pct = abs(self.entry_price - self.stop_loss) / self.entry_price * 100
        tp_pct = abs(self.take_profit - self.entry_price) / self.entry_price * 100

        lines = [
            f"{direction_emoji} OPENCLAW 開倉信號",
            f"━━━━━━━━━━━━━━━━━━",
            f"方向: {direction_text}",
            f"進場: ${self.entry_price:,.2f}",
            f"槓桿: {self.leverage}x",
            f"倉位: ${self.position_size_usd:,.2f}",
            f"",
            f"🛡️ 止損: ${self.stop_loss:,.2f} (-{sl_pct:.2f}%)",
            f"🎯 止盈: ${self.take_profit:,.2f} (+{tp_pct:.2f}%)",
            f"📊 RR: 1:{self.rr_ratio:.1f}",
            f"",
        ]

        # 分批止盈
        if self.tp_levels:
            lines.append("📈 分批止盈:")
            for tp in self.tp_levels:
                tp_dir = "+" if self.action == 'buy' else "-"
                tp_dist = abs(tp['price'] - self.entry_price) / self.entry_price * 100
                lines.append(
                    f"  {tp['label']}: ${tp['price']:,.2f} "
                    f"({tp_dir}{tp_dist:.2f}%) 平 {tp['close_pct']:.0%}"
                )
            lines.append("")

        lines.extend([
            f"💰 風險: ${self.risk_amount_usd:,.2f}",
            f"💎 潛在利潤: ${self.potential_profit_usd:,.2f}",
            f"⚠️ 強平價: ${self.liquidation_price:,.2f}",
            f"━━━━━━━━━━━━━━━━━━",
        ])

        return "\n".join(lines)

    def format_close_notification(
        self,
        exit_price: float,
        pnl_usd: float,
        hold_time_min: int = 0,
    ) -> str:
        """生成平倉推播格式"""
        is_profit = pnl_usd >= 0
        emoji = "✅" if is_profit else "❌"
        pnl_pct = pnl_usd / self.risk_amount_usd * 100 if self.risk_amount_usd else 0
        actual_rr = abs(pnl_usd) / self.risk_amount_usd if self.risk_amount_usd else 0

        lines = [
            f"{emoji} OPENCLAW 平倉報告",
            f"━━━━━━━━━━━━━━━━━━",
            f"方向: {'LONG' if self.action == 'buy' else 'SHORT'}",
            f"進場: ${self.entry_price:,.2f}",
            f"出場: ${exit_price:,.2f}",
            f"槓桿: {self.leverage}x",
            f"",
            f"{'💰' if is_profit else '💸'} 盈虧: {'+' if is_profit else ''}{pnl_usd:,.2f} USD",
            f"📊 實際 RR: {'1:' if is_profit else '-'}{actual_rr:.1f}",
        ]

        if hold_time_min > 0:
            if hold_time_min >= 60:
                lines.append(f"⏱️ 持倉: {hold_time_min // 60}h {hold_time_min % 60}m")
            else:
                lines.append(f"⏱️ 持倉: {hold_time_min}m")

        lines.append(f"━━━━━━━━━━━━━━━━━━")
        return "\n".join(lines)


# ============================================================
# 核心計算
# ============================================================

def calculate_leverage(
    confidence: float,
    config: ContractConfig,
) -> int:
    """
    根據信心度動態計算槓桿

    信心度越高 → 槓桿越大 → 倉位越大
    這是進攻型交易員的核心：高確信度的信號要大膽
    """
    if not config.auto_leverage:
        return config.leverage

    leverage = 10  # 最低基準
    for min_conf, lev in sorted(
        config.confidence_leverage_map.items(), reverse=True
    ):
        if confidence >= min_conf:
            leverage = lev
            break

    return min(leverage, config.max_leverage)


def calculate_structural_stop_loss(
    action: str,
    entry_price: float,
    liquidity_sweep_price: Optional[float] = None,
    protected_level: Optional[float] = None,
    swing_point: Optional[float] = None,
    ob_boundary: Optional[float] = None,
    buffer_pct: float = 0.0008,
    max_sl_pct: float = 0.015,
) -> tuple:
    """
    結構性緊止損計算（進攻型）

    策略：止損盡可能靠近結構點 → 最大化 RR
    優先順序：
      1. 流動性清算點之外（最緊）
      2. OB 邊界之外
      3. 受保護擺動點之外
      4. 最近擺動點之外

    Returns:
        (stop_loss_price, sl_type)
    """
    candidates = []
    if liquidity_sweep_price is not None:
        candidates.append(('liquidity_sweep', liquidity_sweep_price))
    if ob_boundary is not None:
        candidates.append(('ob_boundary', ob_boundary))
    if protected_level is not None:
        candidates.append(('protected_level', protected_level))
    if swing_point is not None:
        candidates.append(('swing_point', swing_point))

    if not candidates:
        # 無結構點位 → 用最大允許止損
        if action == 'buy':
            return entry_price * (1 - max_sl_pct), 'fixed_fallback'
        else:
            return entry_price * (1 + max_sl_pct), 'fixed_fallback'

    if action == 'buy':
        # 做多：取最接近進場價的結構低點（最緊的止損）
        best = max(candidates, key=lambda x: x[1])  # 取最高的低點 = 最緊
        sl = best[1] * (1 - buffer_pct)

        # 確保不超過最大止損
        max_sl = entry_price * (1 - max_sl_pct)
        sl = max(sl, max_sl)
    else:
        best = min(candidates, key=lambda x: x[1])  # 取最低的高點 = 最緊
        sl = best[1] * (1 + buffer_pct)
        max_sl = entry_price * (1 + max_sl_pct)
        sl = min(sl, max_sl)

    return sl, best[0]


def calculate_take_profit_levels(
    action: str,
    entry_price: float,
    stop_loss: float,
    config: ContractConfig,
    next_structure_level: Optional[float] = None,
    liquidity_pool: Optional[float] = None,
    confidence: float = 0.7,
) -> tuple:
    """
    計算分批止盈價位（進攻型）

    高信心度 → 用更激進的 RR 目標
    低信心度 → 保守但仍追求高 RR

    Returns:
        (final_tp_price, tp_levels_list)
    """
    risk = abs(entry_price - stop_loss)
    if risk == 0:
        return entry_price, []

    # 根據信心度選擇目標 RR
    if confidence >= 0.85:
        target_rr = config.aggressive_rr_ratio  # 1:15
    elif confidence >= 0.70:
        target_rr = config.target_rr_ratio      # 1:10
    else:
        target_rr = max(config.min_rr_ratio * 2, 5.0)  # 至少 1:5

    # 計算 RR 目標價
    if action == 'buy':
        rr_target = entry_price + risk * target_rr
    else:
        rr_target = entry_price - risk * target_rr

    # 結構位和流動性池作為額外目標
    # 極限模式：取最遠的目標（貪婪到底）
    final_tp = rr_target
    if next_structure_level is not None:
        if action == 'buy' and next_structure_level > final_tp:
            final_tp = next_structure_level
        elif action == 'sell' and next_structure_level < final_tp:
            final_tp = next_structure_level

    if liquidity_pool is not None:
        if action == 'buy' and liquidity_pool > final_tp:
            final_tp = liquidity_pool
        elif action == 'sell' and liquidity_pool < final_tp:
            final_tp = liquidity_pool

    # 生成分批止盈價位
    tp_levels = []
    for level in config.partial_tp_levels:
        if action == 'buy':
            tp_price = entry_price + risk * level['rr']
            if tp_price > final_tp:
                tp_price = final_tp
        else:
            tp_price = entry_price - risk * level['rr']
            if tp_price < final_tp:
                tp_price = final_tp

        tp_levels.append({
            'price': round(tp_price, 2),
            'rr': level['rr'],
            'close_pct': level['close_pct'],
            'label': level['label'],
        })

    return round(final_tp, 2), tp_levels


def calculate_position_size(
    account_balance: float,
    entry_price: float,
    stop_loss: float,
    leverage: int,
    config: ContractConfig,
    confidence: float = 0.7,
) -> dict:
    """
    計算合約倉位大小

    核心邏輯：
      risk_amount = account_balance * risk_per_trade_pct
      position_size_usd = risk_amount / sl_pct * leverage
      但不超過帳戶餘額 * 槓桿

    高信心度 → 提高 risk_per_trade_pct（更大膽）
    """
    sl_pct = abs(entry_price - stop_loss) / entry_price
    if sl_pct == 0:
        return {'size_usd': 0, 'size_coin': 0, 'margin': 0, 'risk_usd': 0}

    # 根據信心度調整風險比例
    if confidence >= 0.90:
        risk_pct = min(config.max_risk_per_trade_pct, config.risk_per_trade_pct * 1.5)
    elif confidence >= 0.80:
        risk_pct = config.risk_per_trade_pct
    else:
        risk_pct = config.risk_per_trade_pct * 0.7

    risk_usd = account_balance * risk_pct

    # 倉位計算
    # risk_usd = position_size_usd * sl_pct → position_size_usd = risk_usd / sl_pct
    position_size_usd = risk_usd / sl_pct

    # 不超過最大可用保證金
    max_position = account_balance * leverage
    position_size_usd = min(position_size_usd, max_position)

    margin_required = position_size_usd / leverage
    position_size_coin = position_size_usd / entry_price

    return {
        'size_usd': round(position_size_usd, 2),
        'size_coin': round(position_size_coin, 6),
        'margin': round(margin_required, 2),
        'risk_usd': round(risk_usd, 2),
    }


def estimate_liquidation_price(
    action: str,
    entry_price: float,
    leverage: int,
    maintenance_margin_rate: float = 0.004,  # Bitget 一般 0.4%
) -> float:
    """
    預估強平價

    Long: liq = entry * (1 - 1/leverage + maintenance_margin_rate)
    Short: liq = entry * (1 + 1/leverage - maintenance_margin_rate)
    """
    if action == 'buy':
        liq = entry_price * (1 - 1 / leverage + maintenance_margin_rate)
    else:
        liq = entry_price * (1 + 1 / leverage - maintenance_margin_rate)
    return round(liq, 2)


# ============================================================
# 主入口：計算完整合約交易參數
# ============================================================

def calculate_contract_params(
    action: str,
    entry_price: float,
    account_balance: float,
    confidence: float,
    config: ContractConfig,
    liquidity_sweep_price: Optional[float] = None,
    protected_level: Optional[float] = None,
    swing_point: Optional[float] = None,
    ob_boundary: Optional[float] = None,
    next_structure_level: Optional[float] = None,
    liquidity_pool: Optional[float] = None,
) -> Optional[ContractRiskParams]:
    """
    計算完整的合約交易參數

    Pipeline:
      1. 計算結構性止損（最緊）
      2. 檢查止損是否在合理範圍
      3. 計算分批止盈（追求最大 RR）
      4. 計算 RR 比，不達標就不做
      5. 根據信心度計算槓桿
      6. 計算倉位大小
      7. 預估強平價，確保 SL 在強平價之前

    Returns:
        ContractRiskParams or None
    """
    # 1. 結構性止損
    sl, sl_type = calculate_structural_stop_loss(
        action=action,
        entry_price=entry_price,
        liquidity_sweep_price=liquidity_sweep_price,
        protected_level=protected_level,
        swing_point=swing_point,
        ob_boundary=ob_boundary,
        buffer_pct=config.sl_buffer_pct,
        max_sl_pct=config.max_sl_pct,
    )

    # 2. 止損範圍檢查
    sl_pct = abs(entry_price - sl) / entry_price
    if sl_pct > config.max_sl_pct:
        return None  # 止損太遠，結構不夠好
    if sl_pct < 0.0001:
        return None  # 止損太近，不合理

    # 3. 分批止盈
    final_tp, tp_levels = calculate_take_profit_levels(
        action=action,
        entry_price=entry_price,
        stop_loss=sl,
        config=config,
        next_structure_level=next_structure_level,
        liquidity_pool=liquidity_pool,
        confidence=confidence,
    )

    # 4. RR 計算
    risk = abs(entry_price - sl)
    reward = abs(final_tp - entry_price)
    rr_ratio = reward / risk if risk > 0 else 0

    if rr_ratio < config.min_rr_ratio:
        return None  # RR 不達標

    # 5. 動態槓桿
    leverage = calculate_leverage(confidence, config)

    # 6. 倉位大小
    pos = calculate_position_size(
        account_balance=account_balance,
        entry_price=entry_price,
        stop_loss=sl,
        leverage=leverage,
        config=config,
        confidence=confidence,
    )

    # 7. 強平價檢查
    liq_price = estimate_liquidation_price(action, entry_price, leverage)

    # 確保止損在強平價之前觸發
    if action == 'buy' and sl <= liq_price:
        # 止損比強平價還低 → 降槓桿
        leverage = max(5, leverage - 5)
        liq_price = estimate_liquidation_price(action, entry_price, leverage)
        pos = calculate_position_size(
            account_balance, entry_price, sl, leverage, config, confidence
        )
    elif action == 'sell' and sl >= liq_price:
        leverage = max(5, leverage - 5)
        liq_price = estimate_liquidation_price(action, entry_price, leverage)
        pos = calculate_position_size(
            account_balance, entry_price, sl, leverage, config, confidence
        )

    # 追蹤止損
    trailing = None
    if config.use_trailing_stop:
        activation_rr = config.trailing_activation_rr
        if action == 'buy':
            activation_price = entry_price + risk * activation_rr
        else:
            activation_price = entry_price - risk * activation_rr
        trailing = {
            'activation_price': round(activation_price, 2),
            'distance_pct': config.trailing_distance_pct,
        }

    return ContractRiskParams(
        action=action,
        entry_price=round(entry_price, 2),
        stop_loss=round(sl, 2),
        take_profit=round(final_tp, 2),
        rr_ratio=round(rr_ratio, 1),
        leverage=leverage,
        margin_required=pos['margin'],
        position_size_usd=pos['size_usd'],
        position_size_coin=pos['size_coin'],
        risk_amount_usd=pos['risk_usd'],
        potential_profit_usd=round(pos['risk_usd'] * rr_ratio, 2),
        liquidation_price=liq_price,
        tp_levels=tp_levels,
        trailing_stop=trailing,
        sl_type=sl_type,
    )
