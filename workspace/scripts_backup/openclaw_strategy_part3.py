
# ==============================================================================
# SECTION 7: OPENCLAW ENGINE (The Pipeline)
# ==============================================================================

class StepLog(dataclass):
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
        adj = config.optimizer.get_adjustments({'confidence': confidence, 'poi': best_poi.poi_type})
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
        cp.leverage = min(config.contract.max_leverage, int(cp.leverage * adj_lev))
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
