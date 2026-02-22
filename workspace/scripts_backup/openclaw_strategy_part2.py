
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
    
    # 激進設定：初始槓桿調整 2.0x (全力輸出)，風險調整 1.5x
    leverage_adjustment: float = 2.0
    risk_adjustment: float = 1.5
    confidence_bonus: Dict[str, float] = field(default_factory=dict)
    consecutive_wins: int = 0
    consecutive_losses: int = 0
    circuit_breaker_active: bool = False
    circuit_breaker_until: int = 0

class AdaptiveOptimizer:
    def __init__(self, state: AdaptiveState = None):
        self.state = state or AdaptiveState()

    def get_adjustments(self, signal_context: dict) -> dict:
        if self.state.circuit_breaker_active:
            if time.time() * 1000 < self.state.circuit_breaker_until:
                return {'leverage_multiplier': 0, 'risk_multiplier': 0, 'should_trade': False, 'reason': 'Circuit Breaker'}
            self.state.circuit_breaker_active = False

        # 極限攻擊模式：不管連敗，除非連虧 10 次
        lev_mult = self.state.leverage_adjustment
        if self.state.consecutive_losses >= 10: lev_mult *= 0.8 # 稍微降點
        
        # 連勝甚至加碼到爆
        if self.state.consecutive_wins >= 2: lev_mult = min(3.0, lev_mult * 1.2)

        risk_mult = self.state.risk_adjustment
        # POI 加分
        poi = signal_context.get('poi_type','')
        stats = self.state.poi_type_stats.get(poi, {})
        if stats.get('wins', 0) > stats.get('losses', 0): risk_mult *= 1.2
        
        return {
            'leverage_multiplier': round(lev_mult, 2),
            'risk_multiplier': round(risk_mult, 2),
            'confidence_bonus': 0.1, # 總是加分
            'should_trade': True,
            'reason': 'OK (Data Washing Mode)'
        }

    def record_trade(self, t: TradeRecord):
        self.state.trades.append(t)
        self.state.total_trades += 1
        if t.is_winner:
            self.state.consecutive_wins += 1
            self.state.consecutive_losses = 0
        else:
            self.state.consecutive_losses += 1
            self.state.consecutive_wins = 0
            
        # Update Stats logic simplified for brevity
        pass

# ==============================================================================
# SECTION 6: CONTRACT RISK (High Leverage)
# ==============================================================================

@dataclass
class ContractConfig:
    leverage: int = 50             # 默認 50x
    max_leverage: int = 125        # 最大 125x (BTC)
    auto_leverage: bool = True     # 自動拉滿
    risk_per_trade_pct: float = 0.20 # 每次梭哈 20%
    max_risk_per_trade_pct: float = 0.50 # 最大 50%
    min_rr_ratio: float = 1.0      # 1:1 就做
    target_rr_ratio: float = 5.0   # 目標 1:5
    sl_buffer_pct: float = 0.0005
    max_sl_pct: float = 0.02       # 允許寬止損 (2%) 以至於不被輕易洗出去
    tp_levels: list = None
    confidence_leverage_map: dict = None

    def __post_init__(self):
        if not self.confidence_leverage_map:
            # 信心度映射：全面拉高
            self.confidence_leverage_map = {
                0.9: 125, 0.8: 100, 0.7: 75, 0.6: 50, 0.5: 20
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
    
    # 3. Position Size (Aggressive)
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
