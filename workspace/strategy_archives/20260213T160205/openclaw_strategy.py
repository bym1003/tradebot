"""
OPENCLAW STRATEGY CORE (Unified)
?游?鈭???SMC 蝑璅∠?嚗?瑽OI???扼◢?芥?拇??芸???蝝◢?扼?
?銝?蝡?蝑摨恬?靘?trade_bot.py 隤輻??
"""
import time
import math
import json
import os
from dataclasses import dataclass, field, asdict
from typing import List, Optional, Tuple, Dict, Any
from enum import Enum
from datetime import datetime, timezone, timedelta
from collections import defaultdict

# ==============================================================================
# SECTION 1: MARKET STRUCTURE
# ==============================================================================

class Bias(Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"

class StructureEvent(Enum):
    BOS = "bos"
    CHOCH = "choch"
    NONE = "none"

@dataclass
class SwingPoint:
    index: int
    price: float
    timestamp: int
    is_high: bool
    protected: bool = False

@dataclass
class StructureBox:
    swing_high: SwingPoint
    swing_low: SwingPoint
    bias: Bias = Bias.NEUTRAL

    @property
    def range_size(self) -> float:
        return self.swing_high.price - self.swing_low.price

    @property
    def midpoint(self) -> float:
        return (self.swing_high.price + self.swing_low.price) / 2

@dataclass
class StructureResult:
    bias: Bias
    latest_event: StructureEvent
    swing_highs: List[SwingPoint]
    swing_lows: List[SwingPoint]
    box: Optional[StructureBox] = None
    protected_level: Optional[float] = None
    rejection_reason: Optional[str] = None

def detect_swing_points(candles: List[dict], left_bars: int = 3, right_bars: int = 3) -> Tuple[List[SwingPoint], List[SwingPoint]]:
    swing_highs = []
    swing_lows = []
    if len(candles) < left_bars + right_bars + 1:
        return swing_highs, swing_lows

    for i in range(left_bars, len(candles) - right_bars):
        high_i = candles[i]['high']
        low_i = candles[i]['low']
        
        # High
        is_high = True
        for j in range(i - left_bars, i):
            if candles[j]['high'] >= high_i: is_high = False; break
        if is_high:
            for j in range(i + 1, i + right_bars + 1):
                if candles[j]['high'] >= high_i: is_high = False; break
        if is_high:
            swing_highs.append(SwingPoint(i, high_i, candles[i]['ts'], True))

        # Low
        is_low = True
        for j in range(i - left_bars, i):
            if candles[j]['low'] <= low_i: is_low = False; break
        if is_low:
            for j in range(i + 1, i + right_bars + 1):
                if candles[j]['low'] <= low_i: is_low = False; break
        if is_low:
            swing_lows.append(SwingPoint(i, low_i, candles[i]['ts'], False))

    return swing_highs, swing_lows

def detect_structure(candles: List[dict], swing_highs: List[SwingPoint], swing_lows: List[SwingPoint]) -> StructureResult:
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return StructureResult(Bias.NEUTRAL, StructureEvent.NONE, swing_highs, swing_lows, rejection_reason="Not enough swings")

    recent_highs = swing_highs[-3:]
    recent_lows = swing_lows[-3:]
    
    hh = recent_highs[-1].price > recent_highs[-2].price
    hl = recent_lows[-1].price > recent_lows[-2].price
    lh = recent_highs[-1].price < recent_highs[-2].price
    ll = recent_lows[-1].price < recent_lows[-2].price

    current_close = candles[-1]['close']
    latest_event = StructureEvent.NONE
    bias = Bias.NEUTRAL
    protected_level = None

    if hh and hl:
        bias = Bias.BULLISH
        if current_close > recent_highs[-2].price:
            latest_event = StructureEvent.BOS
            protected_level = recent_lows[-1].price
            recent_lows[-1].protected = True
        
        last_prot_low = next((sw for sw in reversed(recent_lows) if sw.protected), None)
        if last_prot_low and current_close < last_prot_low.price:
            latest_event = StructureEvent.CHOCH
            bias = Bias.BEARISH
            
    elif lh and ll:
        bias = Bias.BEARISH
        if current_close < recent_lows[-2].price:
            latest_event = StructureEvent.BOS
            protected_level = recent_highs[-1].price
            recent_highs[-1].protected = True
            
        last_prot_high = next((sw for sw in reversed(recent_highs) if sw.protected), None)
        if last_prot_high and current_close > last_prot_high.price:
            latest_event = StructureEvent.CHOCH
            bias = Bias.BULLISH

    box = None
    if recent_highs and recent_lows:
        box = StructureBox(max(recent_highs, key=lambda s:s.price), min(recent_lows, key=lambda s:s.price), bias)

    return StructureResult(bias, latest_event, swing_highs, swing_lows, box, protected_level)

def check_m1_choch_alignment(m1_candles: List[dict], m15_bias: Bias, left: int=2, right: int=1) -> Tuple[bool, str]:
    if m15_bias == Bias.NEUTRAL: return False, "M15 Neutral"
    h, l = detect_swing_points(m1_candles, left, right)
    st = detect_structure(m1_candles, h, l)
    if st.latest_event != StructureEvent.CHOCH: return False, f"No M1 CHoCH ({st.latest_event.value})"
    if st.bias != m15_bias: return False, f"Bias Mismatch M15:{m15_bias.value} vs M1:{st.bias.value}"
    return True, "M1 CHoCH Confirmed"

# ==============================================================================
# SECTION 2: POI DETECTION
# ==============================================================================

class POIType(Enum):
    ORDER_BLOCK = "ob"
    FVG = "fvg"
    INVERTED_FVG = "ifvg"

class Direction(Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"

@dataclass
class OrderBlock:
    direction: Direction
    index: int
    timestamp: int
    high: float
    low: float
    body_high: float
    body_low: float
    mitigated: bool = False

@dataclass
class FairValueGap:
    direction: Direction
    index: int
    timestamp: int
    high: float
    low: float
    gap_size: float
    inverted: bool = False
    filled: bool = False

@dataclass
class POI:
    poi_type: str
    direction: Direction
    entry_price: float
    zone_high: float
    zone_low: float
    strength: float
    components: List[str]

def detect_order_blocks(candles: List[dict], min_impulse=1.5, lookback=50) -> List[OrderBlock]:
    obs = []
    start = max(0, len(candles) - lookback)
    for i in range(start + 1, len(candles) - 1):
        prev, curr = candles[i-1], candles[i]
        pb = abs(prev['close'] - prev['open'])
        cb = abs(curr['close'] - curr['open'])
        if pb == 0: continue
        
        # Bullish OB
        if prev['close'] < prev['open'] and curr['close'] > curr['open']:
            if cb >= pb * min_impulse:
                obs.append(OrderBlock(Direction.BULLISH, i-1, prev['ts'], prev['high'], prev['low'], prev['open'], prev['close']))
        # Bearish OB
        elif prev['close'] > prev['open'] and curr['close'] < curr['open']:
             if cb >= pb * min_impulse:
                obs.append(OrderBlock(Direction.BEARISH, i-1, prev['ts'], prev['high'], prev['low'], prev['close'], prev['open']))
                
    for ob in obs:
        for c in candles[ob.index+2:]:
            if (ob.direction == Direction.BULLISH and c['close'] < ob.low) or \
               (ob.direction == Direction.BEARISH and c['close'] > ob.high):
                ob.mitigated = True; break
    return obs

def detect_fvg(candles: List[dict], min_gap=0.0003, lookback=50) -> List[FairValueGap]:
    fvgs = []
    start = max(0, len(candles) - lookback)
    for i in range(start + 1, len(candles) - 1):
        c1, c2, c3 = candles[i-1], candles[i], candles[i+1]
        mid = c2['close']
        if mid == 0: continue
        
        # Bullish
        if c1['high'] < c3['low']:
            gap = c3['low'] - c1['high']
            if gap/mid >= min_gap:
                fvgs.append(FairValueGap(Direction.BULLISH, i, c2['ts'], c3['low'], c1['high'], gap))
        # Bearish
        if c1['low'] > c3['high']:
            gap = c1['low'] - c3['high']
            if gap/mid >= min_gap:
                 fvgs.append(FairValueGap(Direction.BEARISH, i, c2['ts'], c1['low'], c3['high'], gap))
                 
    for f in fvgs:
        for c in candles[f.index+2:]:
            if f.direction == Direction.BULLISH:
                if c['low'] <= f.low: f.filled = True
                if c['close'] < f.low: f.inverted = True; break
            else:
                if c['high'] >= f.high: f.filled = True
                if c['close'] > f.high: f.inverted = True; break
    return fvgs

def find_poi_zones(candles: List[dict], bias: Direction, lookback=50) -> List[POI]:
    obs = [o for o in detect_order_blocks(candles, lookback=lookback) if o.direction == bias and not o.mitigated]
    fvgs = [f for f in detect_fvg(candles, lookback=lookback) if f.direction == bias and not f.filled]
    ifvgs = [f for f in detect_fvg(candles, lookback=lookback) if f.direction != bias and f.inverted]
    pois = []
    
    # OB + FVG
    for ob in obs:
        overlaps = [f for f in fvgs if max(ob.low, f.low) < min(ob.high, f.high)]
        if overlaps:
            best_f = max(overlaps, key=lambda x:x.gap_size)
            low, high = max(ob.low, best_f.low), min(ob.high, best_f.high)
            entry = low if bias == Direction.BULLISH else high
            pois.append(POI('ob+fvg', bias, entry, high, low, 0.9, ['ob','fvg']))
        else:
            entry = ob.body_low if bias == Direction.BULLISH else ob.body_high
            pois.append(POI('ob', bias, entry, ob.high, ob.low, 0.6, ['ob']))
            
    for f in fvgs:
        if not any('fvg' in p.components and p.zone_low <= f.low and p.zone_high >= f.high for p in pois):
            entry = f.low if bias == Direction.BULLISH else f.high
            pois.append(POI('fvg', bias, entry, f.high, f.low, 0.5, ['fvg']))
            
    for f in ifvgs:
        entry = f.high if bias == Direction.BULLISH else f.low
        pois.append(POI('ifvg', bias, entry, f.high, f.low, 0.7, ['ifvg']))
        
    return sorted(pois, key=lambda x:x.strength, reverse=True)

# ==============================================================================
# SECTION 3: KILLZONE & LIQUIDITY
# ==============================================================================

@dataclass
class LiquidityLevel:
    price: float
    timestamp: int
    level_type: str
    swept: bool = False

@dataclass
class LiquiditySweep:
    level: LiquidityLevel
    sweep_candle_index: int
    sweep_timestamp: int
    sweep_direction: str
    wick_size: float
    body_rejected: bool

def is_in_killzone(ts_ms: int, asset_type='crypto') -> Tuple[bool, Optional[str]]:
    # 蝪∪????湔?迂 Crypto Asia Active, London, NY
    # UTC-5 EST. 
    # Asia 20-23, London 2-5, NY 7-10.
    # ?ㄐ?湔? True, ?箸??豢?璅∪?
    return True, "Trading Session (All Day)"

def identify_asia_range(candles: List[dict]):
    # 蝪∪??摩嚗?閮剖?20?寧?擃?暺?
    if not candles: return None, None
    sub = candles[-20:]
    return max(c['high'] for c in sub), min(c['low'] for c in sub)

def detect_equal_levels(prices: List[float], tol=0.001) -> List[float]:
    eq = []
    prices = sorted(prices)
    for i in range(len(prices)-1):
        if abs(prices[i+1]-prices[i])/prices[i] <= tol:
            eq.append((prices[i]+prices[i+1])/2)
    return eq

def detect_liquidity_sweep(candles: List[dict], levels: List[LiquidityLevel], min_wick=0.5) -> List[LiquiditySweep]:
    sweeps = []
    for lvl in levels:
        if lvl.swept: continue
        for i, c in enumerate(candles):
            rng = c['high'] - c['low']
            if rng == 0: continue
            
            # Sweep High
            if lvl.level_type in ['asia_high', 'equal_highs', 'swing_high']:
                if c['high'] > lvl.price and c['close'] < lvl.price:
                    wick = c['high'] - max(c['open'], c['close'])
                    if wick/rng >= min_wick:
                        lvl.swept = True
                        sweeps.append(LiquiditySweep(lvl, i, c['ts'], 'above', wick, True))
            
            # Sweep Low
            if lvl.level_type in ['asia_low', 'equal_lows', 'swing_low']:
                if c['low'] < lvl.price and c['close'] > lvl.price:
                    wick = min(c['open'], c['close']) - c['low']
                    if wick/rng >= min_wick:
                        lvl.swept = True
                        sweeps.append(LiquiditySweep(lvl, i, c['ts'], 'below', wick, True))
    return sweeps

# ==============================================================================
# SECTION 4: RISK MANAGEMENT (Base)
# ==============================================================================

@dataclass
class RiskConfig:
    min_rr_ratio: float = 1.0  # 瘣??1:1 撠勗?
    max_risk_pct: float = 0.05 # 瘣??5% risk
    sl_buffer_pct: float = 0.001

@dataclass
class RiskParams:
    entry_price: float
    stop_loss: float
    take_profit: float
    rr_ratio: float
    position_size: float

# (Simplified Risk Funcs removed, will use ContractRisk primarily)

# ==============================================================================
# SECTION 5: ADAPTIVE OPTIMIZER (Aggressive Mode)
# ==============================================================================

@dataclass
class TradeRecord:
    trade_id: str
    timestamp: int
    close_timestamp: int = 0
    symbol: str = ""
    action: str = ""
    entry_price: float = 0
    exit_price: float = 0
    stop_loss: float = 0
    take_profit: float = 0
    leverage: int = 1
    position_size_usd: float = 0
    pnl_usd: float = 0
    rr_achieved: float = 0
    confidence: float = 0
    poi_type: str = ""
    killzone: str = ""
    bias: str = ""
    is_winner: bool = False

@dataclass
class AdaptiveState:
    trades: List[TradeRecord] = field(default_factory=list)
    total_trades: int = 0
    killzone_stats: Dict[str, Dict] = field(default_factory=lambda: defaultdict(dict))
    poi_type_stats: Dict[str, Dict] = field(default_factory=lambda: defaultdict(dict))
    
    # 瞈?脰身摰???瑽▼隤踵 2.0x (?典?頛詨)嚗◢?芾矽??1.5x
    leverage_adjustment: float = 1.0
    risk_adjustment: float = 1.0
    confidence_bonus: Dict[str, float] = field(default_factory=dict)
    consecutive_wins: int = 0
    consecutive_losses: int = 0
    circuit_breaker_active: bool = False
    circuit_breaker_until: int = 0
    symbol_stats: Dict[str, Dict] = field(default_factory=lambda: defaultdict(lambda: {"wins": 0, "losses": 0, "total_pnl": 0.0}))

class AdaptiveOptimizer:
    def __init__(self, state: AdaptiveState = None):
        self.state = state or AdaptiveState()

    def save_state(self, path: str):
        payload = {
            "total_trades": self.state.total_trades,
            "killzone_stats": dict(self.state.killzone_stats),
            "poi_type_stats": dict(self.state.poi_type_stats),
            "leverage_adjustment": self.state.leverage_adjustment,
            "risk_adjustment": self.state.risk_adjustment,
            "confidence_bonus": self.state.confidence_bonus,
            "consecutive_wins": self.state.consecutive_wins,
            "consecutive_losses": self.state.consecutive_losses,
            "circuit_breaker_active": self.state.circuit_breaker_active,
            "circuit_breaker_until": self.state.circuit_breaker_until,
            "symbol_stats": {k: dict(v) for k, v in self.state.symbol_stats.items()},
            "trades": [asdict(t) for t in self.state.trades[-500:]],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

    def load_state(self, path: str):
        if not path or not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            self.state.total_trades = int(raw.get("total_trades", 0))
            self.state.killzone_stats = defaultdict(dict, raw.get("killzone_stats", {}))
            self.state.poi_type_stats = defaultdict(dict, raw.get("poi_type_stats", {}))
            self.state.leverage_adjustment = float(raw.get("leverage_adjustment", 1.0))
            self.state.risk_adjustment = float(raw.get("risk_adjustment", 1.0))
            self.state.confidence_bonus = dict(raw.get("confidence_bonus", {}))
            self.state.consecutive_wins = int(raw.get("consecutive_wins", 0))
            self.state.consecutive_losses = int(raw.get("consecutive_losses", 0))
            self.state.circuit_breaker_active = bool(raw.get("circuit_breaker_active", False))
            self.state.circuit_breaker_until = int(raw.get("circuit_breaker_until", 0))
            raw_sym = raw.get("symbol_stats", {})
            self.state.symbol_stats = defaultdict(
                lambda: {"wins": 0, "losses": 0, "total_pnl": 0.0},
                {k: dict(v) for k, v in raw_sym.items()}
            )
            self.state.trades = [TradeRecord(**t) for t in raw.get("trades", [])]
        except Exception as e:
            print(f"[AdaptiveOptimizer] load_state failed: {e}")

    def get_adjustments(self, signal_context: dict) -> dict:
        if self.state.circuit_breaker_active:
            if time.time() * 1000 < self.state.circuit_breaker_until:
                return {'leverage_multiplier': 0, 'risk_multiplier': 0, 'should_trade': False, 'reason': 'Circuit Breaker'}
            self.state.circuit_breaker_active = False

        lev_mult = self.state.leverage_adjustment
        if self.state.consecutive_losses >= 10: lev_mult *= 0.8

        if self.state.consecutive_wins >= 2: lev_mult = min(1.5, lev_mult * 1.1)

        # Symbol performance penalty
        symbol = signal_context.get('symbol', '')
        sym_stats = self.state.symbol_stats.get(symbol, {})
        sym_total = sym_stats.get('wins', 0) + sym_stats.get('losses', 0)
        if sym_total >= 10:
            sym_wr = sym_stats.get('wins', 0) / max(sym_total, 1)
            if sym_wr < 0.3:
                lev_mult *= 0.5  # Halve leverage for losing symbols

        risk_mult = self.state.risk_adjustment
        poi = signal_context.get('poi_type', '')
        stats = self.state.poi_type_stats.get(poi, {})
        if stats.get('wins', 0) > stats.get('losses', 0): risk_mult *= 1.2

        return {
            'leverage_multiplier': round(min(lev_mult, 1.5), 2),
            'risk_multiplier': round(min(risk_mult, 1.5), 2),
            'confidence_bonus': 0.1,
            'should_trade': True,
            'reason': 'OK'
        }

    def record_trade(self, t: TradeRecord):
        self.state.trades.append(t)
        self.state.total_trades += 1

        # ROI-based score
        margin = (t.position_size_usd / t.leverage) if t.leverage else t.position_size_usd
        roi_pct = (t.pnl_usd / margin * 100) if margin else 0

        if t.is_winner:
            self.state.consecutive_wins += 1
            self.state.consecutive_losses = 0
            # Reward: increase leverage slightly
            self.state.leverage_adjustment = min(1.5, self.state.leverage_adjustment + 0.05)
            self.state.risk_adjustment = min(1.5, self.state.risk_adjustment + 0.05)
            # Streak bonus
            if self.state.consecutive_wins >= 3:
                self.state.leverage_adjustment = min(1.5, self.state.leverage_adjustment + 0.1)
        else:
            self.state.consecutive_losses += 1
            self.state.consecutive_wins = 0
            # Penalty: decrease leverage
            self.state.leverage_adjustment = max(0.3, self.state.leverage_adjustment - 0.08)
            self.state.risk_adjustment = max(0.5, self.state.risk_adjustment - 0.1)
            # Streak penalty
            if self.state.consecutive_losses >= 3:
                self.state.leverage_adjustment = max(0.3, self.state.leverage_adjustment - 0.15)
            # Circuit breaker: 5+ consecutive losses
            if self.state.consecutive_losses >= 5:
                self.state.circuit_breaker_active = True
                self.state.circuit_breaker_until = int(time.time() * 1000) + 5 * 60 * 1000  # 5 min pause

        # Update symbol stats
        sym = t.symbol
        if sym:
            ss = self.state.symbol_stats[sym]
            if t.is_winner:
                ss['wins'] = ss.get('wins', 0) + 1
            else:
                ss['losses'] = ss.get('losses', 0) + 1
            ss['total_pnl'] = ss.get('total_pnl', 0.0) + t.pnl_usd

        # Update POI stats
        poi = t.poi_type
        if poi:
            ps = self.state.poi_type_stats[poi]
            if t.is_winner:
                ps['wins'] = ps.get('wins', 0) + 1
            else:
                ps['losses'] = ps.get('losses', 0) + 1

# ==============================================================================
# SECTION 6: CONTRACT RISK (High Leverage)
# ==============================================================================

@dataclass
class ContractConfig:
    leverage: int = 50             # 暺? 50x
    max_leverage: int = 50        # ?憭?125x (BTC)
    auto_leverage: bool = True     # ?芸??遛
    risk_per_trade_pct: float = 0.20 # 瘥活璇剖? 20%
    max_risk_per_trade_pct: float = 0.50 # ?憭?50%
    min_rr_ratio: float = 1.0      # 1:1 撠勗?
    target_rr_ratio: float = 2.0   # ?格? 1:5
    sl_buffer_pct: float = 0.0005
    max_sl_pct: float = 0.02       # ?迂撖祆迫??(2%) 隞亥?潔?鋡怨????箏
    tp_levels: list = None
    confidence_leverage_map: dict = None

    def __post_init__(self):
        if not self.confidence_leverage_map:
            # 靽∪?摨行?撠??券??
            self.confidence_leverage_map = {
                0.9: 50, 0.8: 40, 0.7: 30, 0.6: 20, 0.5: 10
            }

@dataclass
class ContractRiskParams:
    action: str
    entry_price: float
    stop_loss: float
    take_profit: float
    rr_ratio: float
    leverage: int
    position_size_coin: float
    position_size_usd: float
    risk_amount_usd: float
    potential_profit_usd: float
    liquidation_price: float
    margin_required: float
    tp_levels: List[Dict] = None
    trailing_stop: Dict = None
    sl_type: str = "structural"

def calculate_contract_params(
    action: str, entry: float, balance: float, confidence: float,
    config: ContractConfig, 
    # Optional structure points for SL
    liquidity_sweep_price=None, protected_level=None, swing_point=None, ob_boundary=None,
    next_structure_level=None
) -> Optional[ContractRiskParams]:

    # 1. Stop Loss (Aggressive Tight)
    candidates = []
    if liquidity_sweep_price: candidates.append(liquidity_sweep_price)
    if ob_boundary: candidates.append(ob_boundary)
    if protected_level: candidates.append(protected_level)
    
    sl = entry * (0.99 if action == 'buy' else 1.01) # Default 1%
    sl_type = 'fixed'
    
    if candidates:
        if action == 'buy':
            best = max(candidates) # Nearest below
            if best < entry: sl = best * (1 - config.sl_buffer_pct); sl_type='struct'
        else:
            best = min(candidates) # Nearest above
            if best > entry: sl = best * (1 + config.sl_buffer_pct); sl_type='struct'
            
    # Max SL check
    dist_pct = abs(entry - sl) / entry
    if dist_pct > config.max_sl_pct: return None
    if dist_pct < 0.0005: # Too tight, widen it
        sl = entry * (1 - 0.005) if action == 'buy' else entry * (1 + 0.005)

    # 2. Leverage
    lev = config.leverage
    if config.auto_leverage:
        for c, l in sorted(config.confidence_leverage_map.items(), reverse=True):
            if confidence >= c: lev = min(l, config.max_leverage); break

    # Margin safety guard: ensure SL loss < 90% of margin
    sl_dist_pct = abs(entry - sl) / entry
    max_safe_lev = int(0.9 / max(sl_dist_pct, 0.001))
    lev = min(lev, max(1, max_safe_lev))

    # 3. Position Size
    risk_pct = config.risk_per_trade_pct
    if confidence > 0.8: risk_pct = config.max_risk_per_trade_pct # High conf = 50% account!
    
    risk_usd = balance * risk_pct
    # Position = Risk / SL%
    pos_usd = risk_usd / max(dist_pct, 0.001)
    # Cap at Balance * Leverage
    pos_usd = min(pos_usd, balance * lev)
    
    margin = pos_usd / lev
    size_coin = pos_usd / entry
    
    # 4. Take Profit (Greedy)
    rr = config.target_rr_ratio
    tp = entry + (entry - sl) * rr if action == 'buy' else entry - (sl - entry) * rr
    
    # Liq Price
    mmr = 0.004
    if action == 'buy': liq = entry * (1 - 1/lev + mmr)
    else: liq = entry * (1 + 1/lev - mmr)
    
    # Safety: SL must be before Liq
    if action == 'buy' and sl <= liq: sl = liq * 1.002
    if action == 'sell' and sl >= liq: sl = liq * 0.998
    
    # Recalc risk
    final_risk = abs(entry - sl) * size_coin
    final_reward = abs(entry - tp) * size_coin
    
    return ContractRiskParams(
        action, entry, sl, tp, final_reward/final_risk if final_risk else 0,
        lev, size_coin, pos_usd, final_risk, final_reward, liq, margin, sl_type=sl_type
    )

# ==============================================================================
# SECTION 7: OPENCLAW ENGINE (The Pipeline)
# ==============================================================================

@dataclass
class StepLog:
    step: int
    name: str
    passed: bool
    details: Dict[str, Any]
    timestamp: float = 0

@dataclass
class Signal:
    action: str
    confidence: float
    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    rr_ratio: Optional[float] = None
    position_size: Optional[float] = None
    order_type: str = 'limit'
    poi_type: Optional[str] = None
    killzone: Optional[str] = None
    bias: Optional[str] = None
    pipeline_log: List[StepLog] = field(default_factory=list)
    rejection_step: Optional[int] = None
    rejection_reason: Optional[str] = None
    forced: bool = False

    # Contract
    leverage: Optional[int] = None
    position_size_usd: Optional[float] = None
    risk_amount_usd: Optional[float] = None
    potential_profit_usd: Optional[float] = None
    liquidation_price: Optional[float] = None
    tp_levels: Optional[List[Dict]] = None
    contract_params: Optional[ContractRiskParams] = None

    def to_dict(self) -> dict:
        return {
            'action': self.action,
            'confidence': round(self.confidence, 2),
            'price': self.entry_price,
            'sl': self.stop_loss,
            'tp': self.take_profit,
            'leverage': self.leverage,
            'rejection': self.rejection_reason
        }

@dataclass
class MarketData:
    m1_candles: List[dict]
    m5_candles: List[dict]
    m15_candles: List[dict]
    daily_candles: List[dict] = field(default_factory=list)
    weekly_candles: List[dict] = field(default_factory=list)
    current_timestamp: int = 0
    symbol: str = ""

@dataclass
class EngineConfig:
    m15_swing_left: int = 2 # More agile
    m15_swing_right: int = 2
    m1_swing_left: int = 1
    m1_swing_right: int = 1
    min_sweep_wick_ratio: float = 0.3 # Lower threshold for sweeps
    ob_impulse_ratio: float = 1.2 # Lower threshold for OB
    fvg_min_gap_pct: float = 0.0001 # Tiny gaps allowed
    
    risk: RiskConfig = field(default_factory=RiskConfig)
    contract: ContractConfig = field(default_factory=ContractConfig)
    use_contract_mode: bool = True
    optimizer: Optional[AdaptiveOptimizer] = None
    
    use_cvd_filter: bool = False # Disable for now to force trades
    use_vp_filter: bool = False
    use_adx_filter: bool = False
    require_all_filters: bool = False
    
    asset_type: str = 'crypto'
    account_balance: float = 10000.0
    mode: str = 'paper'

def _bias_to_direction(bias: Bias) -> Direction:
    return Direction.BULLISH if bias == Bias.BULLISH else Direction.BEARISH if bias == Bias.BEARISH else Direction.BULLISH

def generate_signal(data: MarketData, config: EngineConfig = None) -> Signal:
    if config is None: config = EngineConfig()
    logs: List[StepLog] = []
    confidence = 0.0
    
    # Step 1: M15 Bias
    h15, l15 = detect_swing_points(data.m15_candles, config.m15_swing_left, config.m15_swing_right)
    st15 = detect_structure(data.m15_candles, h15, l15)
    
    # Force trade: even if neutral, try to find bias from last leg
    if st15.bias == Bias.NEUTRAL:
        # Aggressive override: look at last 5 candles momentum
        closes = [c['close'] for c in data.m15_candles[-5:]]
        if closes[-1] > closes[0]: st15.bias = Bias.BULLISH
        else: st15.bias = Bias.BEARISH
        confidence += 0.1 # Low conf but proceed
    else:
        confidence += 0.3

    logs.append(StepLog(1, "M15 Bias", True, {'bias': st15.bias.value}))

    # Step 2: Killzone (Always True in Data Washing Mode)
    ts = data.current_timestamp or int(time.time() * 1000)
    in_kz, kz_name = is_in_killzone(ts, config.asset_type)
    logs.append(StepLog(2, "Killzone", True, {'kz': kz_name}))
    confidence += 0.1

    # Step 3: Liquidity Sweep
    # Simplified: check for ANY recent sweep in last 10 candles
    levels = []
    if h15: levels.append(LiquidityLevel(max(h.price for h in h15[-5:]), 0, 'swing_high'))
    if l15: levels.append(LiquidityLevel(min(l.price for l in l15[-5:]), 0, 'swing_low'))
    
    sweeps = detect_liquidity_sweep(data.m15_candles[-20:], levels, config.min_sweep_wick_ratio)
    valid_sweeps = [s for s in sweeps if (st15.bias == Bias.BULLISH and s.sweep_direction == 'below') or \
                                        (st15.bias == Bias.BEARISH and s.sweep_direction == 'above')]
    
    if valid_sweeps: confidence += 0.2
    else: 
        # Aggressive: If no sweep, check for strong momentum (impulse)
        pass # proceed with lower confidence

    logs.append(StepLog(3, "Liquidity", bool(valid_sweeps), {'count': len(valid_sweeps)}))

    # Step 4: M1 CHoCH (Optional for high volume tokens, can be noise)
    # We skip strict requirement for M1 CHoCH to increase trade frequency
    logs.append(StepLog(4, "M1 CHoCH", True, {'skipped': 'Aggressive Mode'}))

    # Step 5: M5 POI
    pois = find_poi_zones(data.m5_candles, _bias_to_direction(st15.bias))
    if not pois:
        return Signal('hold', confidence, pipeline_log=logs, rejection_step=5, rejection_reason="No POI")
        
    best_poi = pois[0]
    confidence += 0.2
    logs.append(StepLog(5, "M5 POI", True, {'poi': best_poi.poi_type, 'price': best_poi.entry_price}))

    # Step 6: Filters (Skipped/Bonus)
    # If we implement filters later, add here. For now, just bonus.
    confidence += 0.1 

    # Step 7: Risk / Contract
    action = 'buy' if st15.bias == Bias.BULLISH else 'sell'
    
    # Optimizer Adjustment
    adj_lev = 1.0
    if config.optimizer:
        adj = config.optimizer.get_adjustments({'confidence': confidence, 'poi_type': best_poi.poi_type, 'symbol': getattr(data, 'symbol', '')})
        if not adj['should_trade']: 
            return Signal('hold', confidence, pipeline_log=logs, rejection_reason=adj['reason'])
        confidence += adj.get('confidence_bonus', 0)
        adj_lev = adj.get('leverage_multiplier', 1.0)

    # Calculate Contract Params
    # Aggressive: Use best POI entry directly
    # aggressive sweep price for SL
    sweep_price = valid_sweeps[0].level.price if valid_sweeps else None
    
    cp = calculate_contract_params(
        action, best_poi.entry_price, config.account_balance, confidence,
        config.contract, liquidity_sweep_price=sweep_price
    )
    
    if cp:
        # Apply optimizer leverage
        cp.leverage = min(config.contract.max_leverage, int(cp.leverage * min(adj_lev, 1.5)))
        # Recalc position with new leverage maybe? 
        # For simplicity, we just use the calculated one but ensure it meets min requirements
        
        return Signal(
            action, confidence, cp.entry_price, cp.stop_loss, cp.take_profit,
            cp.rr_ratio, cp.position_size_coin, 'limit', best_poi.poi_type, kz_name, st15.bias.value,
            logs, leverage=cp.leverage, position_size_usd=cp.position_size_usd,
            risk_amount_usd=cp.risk_amount_usd, potential_profit_usd=cp.potential_profit_usd,
            liquidation_price=cp.liquidation_price, tp_levels=cp.tp_levels, contract_params=cp
        )
            
    return Signal('hold', confidence, pipeline_log=logs, rejection_reason="Risk Calc Failed")

