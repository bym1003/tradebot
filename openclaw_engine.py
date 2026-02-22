"""
OPENCLAW SMC 策略引擎 - 五步驟管線 (Pipeline)

這是取代原本 smc_strategy.py 的核心模組。
每一步都有獨立的判斷函數，任一步驟失敗即停止（短路邏輯）。
所有決策都有完整的日誌輸出，方便回測和優化。
"""
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from enum import Enum

from core.market_structure import (
    Bias, StructureEvent, detect_swing_points, detect_structure,
    check_m1_choch_alignment, StructureResult, SwingPoint,
)
from core.poi_detection import (
    Direction, POI, find_poi_zones, detect_order_blocks, detect_fvg,
)
from core.killzone_liquidity import (
    is_in_killzone, identify_asia_session_range,
    detect_liquidity_sweep, detect_equal_levels,
    LiquidityLevel, LiquiditySweep,
)
from core.risk_management import (
    RiskConfig, RiskParams, calculate_risk_params,
)
from core.contract_risk import (
    ContractConfig, ContractRiskParams, calculate_contract_params,
)
from core.adaptive_optimizer import (
    AdaptiveOptimizer, AdaptiveState, TradeRecord,
)
from filters.advanced_filters import (
    apply_filters, FilterResult,
)


class SignalAction(Enum):
    BUY = "buy"
    SELL = "sell"
    HOLD = "hold"


@dataclass
class StepLog:
    """單一步驟的執行日誌"""
    step: int
    name: str
    passed: bool
    details: Dict[str, Any]
    timestamp: float = 0

    def __post_init__(self):
        if self.timestamp == 0:
            self.timestamp = time.time()


@dataclass
class Signal:
    """最終信號輸出"""
    action: str                    # 'buy', 'sell', 'hold'
    confidence: float              # 0-1 信心度
    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    rr_ratio: Optional[float] = None
    position_size: Optional[float] = None
    order_type: str = 'limit'      # 'limit' (掛單) 或 'market'
    poi_type: Optional[str] = None # POI 類型
    killzone: Optional[str] = None # 觸發的 Killzone
    bias: Optional[str] = None     # M15 方向偏見
    pipeline_log: List[StepLog] = field(default_factory=list)
    rejection_step: Optional[int] = None
    rejection_reason: Optional[str] = None

    # 合約交易擴展
    leverage: Optional[int] = None
    position_size_usd: Optional[float] = None
    margin_required: Optional[float] = None
    risk_amount_usd: Optional[float] = None
    potential_profit_usd: Optional[float] = None
    liquidation_price: Optional[float] = None
    tp_levels: Optional[List[Dict]] = None
    trailing_stop: Optional[Dict] = None
    contract_params: Optional[ContractRiskParams] = None

    def to_dict(self) -> dict:
        """轉換為字典（向後相容舊格式）"""
        result = {
            'action': self.action,
            'confidence': round(self.confidence, 2),
        }
        if self.action != 'hold':
            result.update({
                'price': self.entry_price,
                'type': self.order_type,
                'sl': self.stop_loss,
                'tp': self.take_profit,
                'rr': self.rr_ratio,
                'size': self.position_size,
                'poi_type': self.poi_type,
                'killzone': self.killzone,
                'bias': self.bias,
            })
        if self.rejection_reason:
            result['rejection'] = self.rejection_reason
            result['rejection_step'] = self.rejection_step
        return result

    def print_summary(self) -> str:
        """可讀的信號摘要"""
        lines = [f"{'='*60}"]
        lines.append(f"OPENCLAW Signal: {self.action.upper()}")
        lines.append(f"{'='*60}")
        lines.append(f"  Confidence: {self.confidence:.0%}")
        lines.append(f"  Bias: {self.bias}")

        if self.action != 'hold':
            lines.append(f"  Entry: {self.entry_price}")
            lines.append(f"  Stop Loss: {self.stop_loss}")
            lines.append(f"  Take Profit: {self.take_profit}")
            lines.append(f"  RR Ratio: 1:{self.rr_ratio}")
            lines.append(f"  Position Size: {self.position_size}")
            lines.append(f"  POI Type: {self.poi_type}")
            lines.append(f"  Killzone: {self.killzone}")
        else:
            lines.append(f"  Rejected at Step {self.rejection_step}: {self.rejection_reason}")

        lines.append(f"\n  Pipeline:")
        for log in self.pipeline_log:
            status = "✅" if log.passed else "❌"
            lines.append(f"    {status} Step {log.step}: {log.name}")

        return "\n".join(lines)


@dataclass
class MarketData:
    """
    策略所需的多時框市場數據

    K線格式：
    {'ts': int, 'open': float, 'high': float, 'low': float, 'close': float, 'vol': float}
    """
    m1_candles: List[dict]
    m5_candles: List[dict]
    m15_candles: List[dict]
    daily_candles: List[dict] = field(default_factory=list)
    weekly_candles: List[dict] = field(default_factory=list)
    current_timestamp: int = 0


@dataclass
class EngineConfig:
    """引擎配置"""
    # 結構偵測
    m15_swing_left: int = 3
    m15_swing_right: int = 3
    m1_swing_left: int = 2
    m1_swing_right: int = 1

    # 流動性
    min_sweep_wick_ratio: float = 0.5

    # POI
    ob_impulse_ratio: float = 1.5
    fvg_min_gap_pct: float = 0.0003

    # 風險（舊版相容）
    risk: RiskConfig = field(default_factory=RiskConfig)

    # 合約交易配置（新版）
    contract: ContractConfig = field(default_factory=ContractConfig)
    use_contract_mode: bool = True  # True = 合約模式, False = 現貨模式

    # 自適應優化器
    optimizer: Optional[AdaptiveOptimizer] = None

    # 過濾器
    use_cvd_filter: bool = True
    use_vp_filter: bool = True
    use_adx_filter: bool = True
    require_all_filters: bool = False

    # 資產
    asset_type: str = 'crypto'

    # 帳戶
    account_balance: float = 10000.0

    # 模式
    mode: str = 'paper'


def _bias_to_direction(bias: Bias) -> Direction:
    if bias == Bias.BULLISH:
        return Direction.BULLISH
    elif bias == Bias.BEARISH:
        return Direction.BEARISH
    return Direction.BULLISH


def generate_signal(data: MarketData, config: EngineConfig = None) -> Signal:
    """
    OPENCLAW 五步驟管線 - 主入口

    Pipeline:
      Step 1: M15 方向偏見 → Step 2: Killzone → Step 3: 流動性清算 →
      Step 4: M1 CHoCH → Step 5: M5 POI → Filters → Risk → SIGNAL

    任何一步失敗即短路返回 HOLD。
    """
    if config is None:
        config = EngineConfig()

    logs: List[StepLog] = []
    confidence = 0.0

    # ================================================================
    # STEP 1: M15 方向偏見
    # ================================================================
    m15_highs, m15_lows = detect_swing_points(
        data.m15_candles,
        left_bars=config.m15_swing_left,
        right_bars=config.m15_swing_right,
    )
    m15_structure = detect_structure(data.m15_candles, m15_highs, m15_lows)

    step1 = StepLog(
        step=1, name="M15 方向偏見",
        passed=m15_structure.bias != Bias.NEUTRAL,
        details={
            'bias': m15_structure.bias.value,
            'event': m15_structure.latest_event.value,
            'protected_level': m15_structure.protected_level,
        },
    )
    logs.append(step1)
    if not step1.passed:
        return Signal(action='hold', confidence=0, bias='neutral',
                      pipeline_log=logs, rejection_step=1,
                      rejection_reason="M15 結構為 NEUTRAL（箱體內部），不交易")
    confidence += 0.20

    # ================================================================
    # STEP 2: Killzone 時間窗口
    # ================================================================
    ts = data.current_timestamp or (
        data.m1_candles[-1]['ts'] if data.m1_candles else int(time.time() * 1000)
    )
    in_kz, kz_name = is_in_killzone(ts, asset_type=config.asset_type)

    step2 = StepLog(
        step=2, name="Killzone 時間窗口",
        passed=in_kz,
        details={'killzone': kz_name, 'timestamp': ts},
    )
    logs.append(step2)
    if not step2.passed:
        return Signal(action='hold', confidence=confidence,
                      bias=m15_structure.bias.value, pipeline_log=logs,
                      rejection_step=2, rejection_reason="不在 Killzone 時段內")
    confidence += 0.15

    # ================================================================
    # STEP 3: 流動性清算確認
    # ================================================================
    asia_high, asia_low = identify_asia_session_range(data.m15_candles)

    liquidity_levels = []
    if asia_high is not None:
        liquidity_levels.append(
            LiquidityLevel(price=asia_high, timestamp=ts, level_type='asia_high'))
    if asia_low is not None:
        liquidity_levels.append(
            LiquidityLevel(price=asia_low, timestamp=ts, level_type='asia_low'))

    # 等高/等低點
    if m15_highs:
        for p in detect_equal_levels([s.price for s in m15_highs[-5:]]):
            liquidity_levels.append(
                LiquidityLevel(price=p, timestamp=ts, level_type='equal_highs'))
    if m15_lows:
        for p in detect_equal_levels([s.price for s in m15_lows[-5:]]):
            liquidity_levels.append(
                LiquidityLevel(price=p, timestamp=ts, level_type='equal_lows'))

    sweeps = detect_liquidity_sweep(
        data.m15_candles, liquidity_levels,
        min_wick_ratio=config.min_sweep_wick_ratio,
    )

    # 看漲 → 掃了低點; 看跌 → 掃了高點
    valid_sweeps = [
        s for s in sweeps
        if (m15_structure.bias == Bias.BULLISH and s.sweep_direction == 'below')
        or (m15_structure.bias == Bias.BEARISH and s.sweep_direction == 'above')
    ]

    step3 = StepLog(
        step=3, name="流動性清算確認",
        passed=len(valid_sweeps) > 0,
        details={
            'asia_range': f"{asia_low} - {asia_high}",
            'levels_monitored': len(liquidity_levels),
            'sweeps_found': len(valid_sweeps),
        },
    )
    logs.append(step3)
    if not step3.passed:
        return Signal(action='hold', confidence=confidence,
                      bias=m15_structure.bias.value, killzone=kz_name,
                      pipeline_log=logs, rejection_step=3,
                      rejection_reason="未偵測到有效的流動性清算")
    confidence += 0.20

    best_sweep = max(valid_sweeps, key=lambda s: s.wick_size)
    sweep_extreme = (
        data.m15_candles[best_sweep.sweep_candle_index]['low']
        if m15_structure.bias == Bias.BULLISH
        else data.m15_candles[best_sweep.sweep_candle_index]['high']
    )

    # ================================================================
    # STEP 4: M1 CHoCH 確認
    # ================================================================
    m1_ok, m1_reason = check_m1_choch_alignment(
        data.m1_candles, m15_structure.bias,
        left_bars=config.m1_swing_left, right_bars=config.m1_swing_right,
    )

    step4 = StepLog(
        step=4, name="M1 CHoCH 確認",
        passed=m1_ok,
        details={'reason': m1_reason},
    )
    logs.append(step4)
    if not step4.passed:
        return Signal(action='hold', confidence=confidence,
                      bias=m15_structure.bias.value, killzone=kz_name,
                      pipeline_log=logs, rejection_step=4,
                      rejection_reason=m1_reason)
    confidence += 0.20

    # ================================================================
    # STEP 5: M5 POI 精確進場
    # ================================================================
    direction = _bias_to_direction(m15_structure.bias)
    pois = find_poi_zones(data.m5_candles, direction)

    step5 = StepLog(
        step=5, name="M5 POI 精確進場",
        passed=len(pois) > 0,
        details={
            'poi_count': len(pois),
            'best': {
                'type': pois[0].poi_type,
                'entry': pois[0].entry_price,
                'strength': pois[0].strength,
            } if pois else None,
        },
    )
    logs.append(step5)
    if not step5.passed:
        return Signal(action='hold', confidence=confidence,
                      bias=m15_structure.bias.value, killzone=kz_name,
                      pipeline_log=logs, rejection_step=5,
                      rejection_reason="未找到有效的 M5 POI")
    confidence += 0.15

    best_poi = pois[0]

    # ================================================================
    # FILTERS: 進階過濾器（加分，非否決）
    # ================================================================
    filter_result = apply_filters(
        daily_candles=data.daily_candles,
        weekly_candles=data.weekly_candles,
        entry_candles=data.m5_candles,
        direction=m15_structure.bias.value,
        require_all=config.require_all_filters,
    )

    logs.append(StepLog(
        step=6, name="進階過濾器",
        passed=filter_result.passed,
        details={'rejections': filter_result.rejection_reasons},
    ))
    if filter_result.passed:
        confidence += 0.10

    # ================================================================
    # RISK MANAGEMENT: 合約交易風險計算
    # ================================================================
    action = 'buy' if m15_structure.bias == Bias.BULLISH else 'sell'

    # 自適應調整
    adj = {'leverage_multiplier': 1.0, 'risk_multiplier': 1.0,
           'confidence_bonus': 0.0, 'should_trade': True}
    if config.optimizer:
        adj = config.optimizer.get_adjustments({
            'confidence': confidence,
            'poi_type': best_poi.poi_type,
            'killzone': kz_name,
            'bias': m15_structure.bias.value,
        })
        if not adj['should_trade']:
            return Signal(
                action='hold', confidence=confidence,
                bias=m15_structure.bias.value, killzone=kz_name,
                pipeline_log=logs, rejection_step=7,
                rejection_reason=adj.get('reason', '自適應優化器否決'),
            )
        confidence = min(confidence + adj['confidence_bonus'], 1.0)

    if config.use_contract_mode:
        # === 合約模式（進攻型）===
        contract_params = calculate_contract_params(
            action=action,
            entry_price=best_poi.entry_price,
            account_balance=config.account_balance,
            confidence=confidence,
            config=config.contract,
            liquidity_sweep_price=sweep_extreme,
            protected_level=m15_structure.protected_level,
            swing_point=(
                m15_lows[-1].price if action == 'buy' and m15_lows
                else m15_highs[-1].price if action == 'sell' and m15_highs
                else None
            ),
            ob_boundary=(
                best_poi.zone_low if action == 'buy' else best_poi.zone_high
            ),
        )

        # 應用自適應槓桿調整
        if contract_params and adj['leverage_multiplier'] != 1.0:
            adjusted_lev = int(contract_params.leverage * adj['leverage_multiplier'])
            contract_params.leverage = max(5, min(config.contract.max_leverage, adjusted_lev))

        logs.append(StepLog(
            step=7, name="合約風險管理",
            passed=contract_params is not None,
            details={
                'entry': best_poi.entry_price,
                'sl': contract_params.stop_loss if contract_params else None,
                'tp': contract_params.take_profit if contract_params else None,
                'rr': contract_params.rr_ratio if contract_params else None,
                'leverage': contract_params.leverage if contract_params else None,
                'position_usd': contract_params.position_size_usd if contract_params else None,
                'risk_usd': contract_params.risk_amount_usd if contract_params else None,
                'profit_usd': contract_params.potential_profit_usd if contract_params else None,
                'liq_price': contract_params.liquidation_price if contract_params else None,
                'adaptive_adj': adj,
            },
        ))

        if contract_params is None:
            return Signal(
                action='hold', confidence=confidence,
                bias=m15_structure.bias.value, killzone=kz_name,
                pipeline_log=logs, rejection_step=7,
                rejection_reason=f"合約參數計算失敗 (RR < 1:{config.contract.min_rr_ratio} 或止損超限)",
            )

        return Signal(
            action=action,
            confidence=min(confidence, 1.0),
            entry_price=contract_params.entry_price,
            stop_loss=contract_params.stop_loss,
            take_profit=contract_params.take_profit,
            rr_ratio=contract_params.rr_ratio,
            position_size=contract_params.position_size_coin,
            order_type='limit',
            poi_type=best_poi.poi_type,
            killzone=kz_name,
            bias=m15_structure.bias.value,
            pipeline_log=logs,
            # 合約擴展
            leverage=contract_params.leverage,
            position_size_usd=contract_params.position_size_usd,
            margin_required=contract_params.margin_required,
            risk_amount_usd=contract_params.risk_amount_usd,
            potential_profit_usd=contract_params.potential_profit_usd,
            liquidation_price=contract_params.liquidation_price,
            tp_levels=contract_params.tp_levels,
            trailing_stop=contract_params.trailing_stop,
            contract_params=contract_params,
        )

    else:
        # === 現貨模式（舊版相容）===
        risk_params = calculate_risk_params(
            action=action,
            entry_price=best_poi.entry_price,
            account_balance=config.account_balance,
            config=config.risk,
            liquidity_sweep_price=sweep_extreme,
            protected_level=m15_structure.protected_level,
            swing_point=(
                m15_lows[-1].price if action == 'buy' and m15_lows
                else m15_highs[-1].price if action == 'sell' and m15_highs
                else None
            ),
            ob_boundary=(
                best_poi.zone_low if action == 'buy' else best_poi.zone_high
            ),
        )

        logs.append(StepLog(
            step=7, name="風險管理",
            passed=risk_params is not None,
            details={
                'entry': best_poi.entry_price,
                'sl': risk_params.stop_loss if risk_params else None,
                'tp': risk_params.take_profit if risk_params else None,
                'rr': risk_params.rr_ratio if risk_params else None,
                'min_rr': config.risk.min_rr_ratio,
            },
        ))

        if risk_params is None:
            return Signal(
                action='hold', confidence=confidence,
                bias=m15_structure.bias.value, killzone=kz_name,
                pipeline_log=logs, rejection_step=7,
                rejection_reason=f"RR 比不達最低要求 (min: 1:{config.risk.min_rr_ratio})",
            )

        return Signal(
            action=action,
            confidence=min(confidence, 1.0),
            entry_price=best_poi.entry_price,
            stop_loss=risk_params.stop_loss,
            take_profit=risk_params.take_profit,
            rr_ratio=risk_params.rr_ratio,
            position_size=risk_params.position_size,
            order_type='limit',
            poi_type=best_poi.poi_type,
            killzone=kz_name,
            bias=m15_structure.bias.value,
            pipeline_log=logs,
        )


# ============================================================
# 向後相容的包裝器（兼容舊版 smc_strategy.py 的介面）
# ============================================================

def generate_signal_legacy(features: dict, state: dict, config: dict = None) -> dict:
    """
    向後相容包裝器：將舊版 features/state 格式轉換為新版 MarketData

    這個函數讓你可以在不修改現有調用代碼的情況下使用新引擎。
    但建議盡快遷移到直接使用 generate_signal(MarketData, EngineConfig)。
    """
    # 從 features 中提取數據
    data = MarketData(
        m1_candles=features.get('m1_candles', []),
        m5_candles=features.get('m5_candles', []),
        m15_candles=features.get('m15_candles', []),
        daily_candles=features.get('daily_candles', []),
        weekly_candles=features.get('weekly_candles', []),
        current_timestamp=features.get('current_timestamp', 0),
    )

    engine_config = EngineConfig(
        mode=state.get('mode', 'paper'),
        account_balance=state.get('account_balance', 10000),
    )

    if config:
        risk_cfg = config.get('risk', {})
        if risk_cfg:
            engine_config.risk = RiskConfig(
                min_rr_ratio=risk_cfg.get('min_rr_ratio', 3.0),
                max_risk_pct=risk_cfg.get('max_risk_pct', 0.01),
            )

    signal = generate_signal(data, engine_config)
    return signal.to_dict()
