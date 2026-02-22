"""
OPENCLAW SMC - 自適應優化器

核心理念：
  不是改變 SMC 的邏輯核心，而是根據交易結果動態調整「參數」
  - 哪個 Killzone 勝率最高？→ 加權
  - OB+FVG 重疊 vs 單獨 OB 哪個更賺？→ 調整信心度加分
  - 止損放在哪個結構點最少被掃？→ 調整 buffer
  - 最近連虧？→ 降槓桿，不是停止交易

SMC 核心不變，參數圍繞數據持續進化。
"""
import json
import time
import math
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional
from collections import defaultdict


@dataclass
class TradeRecord:
    """單筆交易記錄"""
    trade_id: str
    timestamp: int            # 開倉時間 (ms)
    close_timestamp: int = 0  # 平倉時間 (ms)
    symbol: str = ""
    action: str = ""          # 'buy' / 'sell'
    entry_price: float = 0
    exit_price: float = 0
    stop_loss: float = 0
    take_profit: float = 0
    leverage: int = 1
    position_size_usd: float = 0
    pnl_usd: float = 0
    pnl_pct: float = 0
    rr_achieved: float = 0    # 實際達到的 RR
    rr_target: float = 0      # 目標 RR

    # SMC 上下文
    confidence: float = 0
    poi_type: str = ""        # 'ob', 'fvg', 'ob+fvg', 'ifvg'
    killzone: str = ""        # 'London', 'New York', 'Crypto Asia'
    bias: str = ""            # 'bullish', 'bearish'
    sl_type: str = ""         # 'liquidity_sweep', 'ob_boundary', etc.

    # 結果
    is_winner: bool = False
    hit_sl: bool = False
    hit_tp: bool = False
    manual_close: bool = False


@dataclass
class AdaptiveState:
    """自適應狀態（持久化存儲）"""
    # 交易記錄
    trades: List[TradeRecord] = field(default_factory=list)
    total_trades: int = 0

    # 統計數據（按維度）
    killzone_stats: Dict[str, Dict] = field(default_factory=dict)
    poi_type_stats: Dict[str, Dict] = field(default_factory=dict)
    sl_type_stats: Dict[str, Dict] = field(default_factory=dict)
    confidence_band_stats: Dict[str, Dict] = field(default_factory=dict)

    # 動態參數調整
    leverage_adjustment: float = 1.0       # 槓桿乘數 (0.5 - 1.5)
    risk_adjustment: float = 1.0           # 風險乘數 (0.5 - 1.5)
    confidence_bonus: Dict[str, float] = field(default_factory=dict)

    # 連續勝敗追蹤
    consecutive_wins: int = 0
    consecutive_losses: int = 0
    max_consecutive_losses: int = 0

    # 熔斷
    circuit_breaker_active: bool = False
    circuit_breaker_until: int = 0         # 暫停到什麼時候 (ms)

    # 最後更新
    last_updated: int = 0


class AdaptiveOptimizer:
    """
    自適應優化器

    使用方式：
        optimizer = AdaptiveOptimizer()
        optimizer.load_state("state.json")  # 載入歷史

        # 開倉前：取得調整後的參數
        adjustments = optimizer.get_adjustments(signal)

        # 平倉後：記錄結果，自動調整
        optimizer.record_trade(trade_record)
        optimizer.save_state("state.json")
    """

    def __init__(self, state: AdaptiveState = None):
        self.state = state or AdaptiveState()

    # ============================================================
    # 核心：取得調整後的參數
    # ============================================================

    def get_adjustments(self, signal_context: dict) -> dict:
        """
        根據歷史表現，動態調整交易參數

        Args:
            signal_context: {
                'confidence': float,
                'poi_type': str,
                'killzone': str,
                'bias': str,
            }

        Returns:
            {
                'leverage_multiplier': float,    # 槓桿乘數
                'risk_multiplier': float,        # 風險乘數
                'confidence_bonus': float,       # 信心度加分
                'should_trade': bool,            # 是否應該交易
                'reason': str,                   # 原因
            }
        """
        # 熔斷檢查
        if self.state.circuit_breaker_active:
            now = int(time.time() * 1000)
            if now < self.state.circuit_breaker_until:
                remaining_min = (self.state.circuit_breaker_until - now) / 60000
                return {
                    'leverage_multiplier': 0,
                    'risk_multiplier': 0,
                    'confidence_bonus': 0,
                    'should_trade': False,
                    'reason': f'熔斷中，剩餘 {remaining_min:.0f} 分鐘',
                }
            else:
                self.state.circuit_breaker_active = False

        poi_type = signal_context.get('poi_type', '')
        killzone = signal_context.get('killzone', '')
        confidence = signal_context.get('confidence', 0)

        # --- 槓桿調整 ---
        lev_mult = self.state.leverage_adjustment

        # 連敗：只是小降，不恐慌（Paper 模式要收集數據）
        if self.state.consecutive_losses >= 5:
            lev_mult *= 0.75  # 連虧5次才降 25%
        elif self.state.consecutive_losses >= 3:
            lev_mult *= 0.85  # 連虧3次降 15%
        # 連虧 1-2 次不調整，正常波動

        # 連勝加碼：大膽追擊
        if self.state.consecutive_wins >= 5:
            lev_mult *= 1.4   # 連勝5次 → 加 40%
        elif self.state.consecutive_wins >= 3:
            lev_mult *= 1.25  # 連勝3次 → 加 25%
        elif self.state.consecutive_wins >= 2:
            lev_mult *= 1.1   # 連勝2次 → 加 10%

        lev_mult = max(0.6, min(2.0, lev_mult))  # 上限拉到 2x

        # --- 風險調整 ---
        risk_mult = self.state.risk_adjustment

        # 根據 POI 類型歷史勝率調整
        poi_stats = self.state.poi_type_stats.get(poi_type)
        if poi_stats and poi_stats.get('total', 0) >= 3:  # 只要3筆就開始調
            poi_wr = poi_stats.get('wins', 0) / poi_stats['total']
            if poi_wr >= 0.5:
                risk_mult *= 1.3  # 高勝率 POI → 大幅加碼
            elif poi_wr >= 0.35:
                risk_mult *= 1.1
            elif poi_wr < 0.2:
                risk_mult *= 0.85

        risk_mult = max(0.6, min(2.0, risk_mult))  # 上限拉到 2x

        # --- 信心度加分 ---
        conf_bonus = 0.0

        # Killzone 歷史表現
        kz_stats = self.state.killzone_stats.get(killzone)
        if kz_stats and kz_stats.get('total', 0) >= 5:
            kz_wr = kz_stats.get('wins', 0) / kz_stats['total']
            if kz_wr >= 0.45:
                conf_bonus += 0.05  # 好 Killzone 加分

        # POI 類型加分
        if poi_type == 'ob+fvg':
            conf_bonus += self.state.confidence_bonus.get('ob+fvg', 0.05)
        elif poi_type == 'ifvg':
            conf_bonus += self.state.confidence_bonus.get('ifvg', 0.03)

        return {
            'leverage_multiplier': round(lev_mult, 2),
            'risk_multiplier': round(risk_mult, 2),
            'confidence_bonus': round(conf_bonus, 3),
            'should_trade': True,
            'reason': 'OK',
        }

    # ============================================================
    # 記錄交易結果並自動調整
    # ============================================================

    def record_trade(self, trade: TradeRecord):
        """記錄一筆交易，並根據結果調整參數"""
        self.state.trades.append(trade)
        self.state.total_trades += 1
        self.state.last_updated = int(time.time() * 1000)

        # 更新連勝連敗
        if trade.is_winner:
            self.state.consecutive_wins += 1
            self.state.consecutive_losses = 0
        else:
            self.state.consecutive_losses += 1
            self.state.consecutive_wins = 0
            self.state.max_consecutive_losses = max(
                self.state.max_consecutive_losses,
                self.state.consecutive_losses
            )

        # 更新各維度統計
        self._update_dimension_stats('killzone_stats', trade.killzone, trade)
        self._update_dimension_stats('poi_type_stats', trade.poi_type, trade)
        self._update_dimension_stats('sl_type_stats', trade.sl_type, trade)

        conf_band = self._confidence_band(trade.confidence)
        self._update_dimension_stats('confidence_band_stats', conf_band, trade)

        # 執行自適應調整
        self._adapt()

    def _update_dimension_stats(self, stat_name: str, key: str, trade: TradeRecord):
        """更新某個維度的統計"""
        stats = getattr(self.state, stat_name)
        if key not in stats:
            stats[key] = {
                'total': 0, 'wins': 0, 'losses': 0,
                'total_pnl': 0, 'avg_rr': 0, 'best_rr': 0,
            }
        s = stats[key]
        s['total'] += 1
        if trade.is_winner:
            s['wins'] += 1
        else:
            s['losses'] += 1
        s['total_pnl'] += trade.pnl_usd
        s['avg_rr'] = s['total_pnl'] / s['total'] if s['total'] > 0 else 0
        s['best_rr'] = max(s.get('best_rr', 0), trade.rr_achieved)

    def _confidence_band(self, confidence: float) -> str:
        if confidence >= 0.85:
            return 'high_85+'
        elif confidence >= 0.70:
            return 'mid_70-85'
        else:
            return 'low_60-70'

    # ============================================================
    # 自適應調整邏輯
    # ============================================================

    def _adapt(self):
        """根據最近的交易表現，調整內部參數（極限進攻版）"""
        recent = self.state.trades[-20:]  # 最近20筆
        if len(recent) < 3:  # 3筆就開始調整（更快學習）
            return

        # --- 整體勝率 ---
        wins = sum(1 for t in recent if t.is_winner)
        wr = wins / len(recent)
        avg_rr = self._avg_rr(recent)

        # 賺錢就加碼，虧錢只小降
        if wr >= 0.35 and avg_rr >= 1.5:
            # 有正期望值 → 全力加速
            self.state.leverage_adjustment = min(2.0, self.state.leverage_adjustment + 0.1)
            self.state.risk_adjustment = min(1.8, self.state.risk_adjustment + 0.08)
        elif wr >= 0.25:
            # 勉強打平 → 維持
            pass
        elif wr < 0.20:
            # 真的很差 → 小降（不是砍半）
            self.state.leverage_adjustment = max(0.7, self.state.leverage_adjustment - 0.08)
            self.state.risk_adjustment = max(0.7, self.state.risk_adjustment - 0.05)

        # --- POI 類型優化（更激進的加減分）---
        for poi_type, stats in self.state.poi_type_stats.items():
            if stats['total'] >= 3:  # 3筆就調
                poi_wr = stats['wins'] / stats['total']
                avg_pnl = stats['total_pnl'] / stats['total']
                if poi_wr >= 0.5 or avg_pnl > 0:
                    self.state.confidence_bonus[poi_type] = 0.10  # 大幅加分
                elif poi_wr >= 0.30:
                    self.state.confidence_bonus[poi_type] = 0.05
                else:
                    self.state.confidence_bonus[poi_type] = -0.03  # 只小扣，不重罰

        # --- 熔斷邏輯（極度寬鬆 — Paper 模式要數據）---
        if self.state.consecutive_losses >= 8:
            self._activate_circuit_breaker(30)  # 連虧8次才暫停，且只停30分鐘
        elif self.state.consecutive_losses >= 5:
            # 連虧5次：降一點，但不停
            self.state.leverage_adjustment = max(0.6, self.state.leverage_adjustment * 0.8)
        # 連虧3次：完全不處理，繼續打

    def _avg_rr(self, trades: List[TradeRecord]) -> float:
        winners = [t for t in trades if t.is_winner]
        if not winners:
            return 0
        return sum(t.rr_achieved for t in winners) / len(winners)

    def _activate_circuit_breaker(self, minutes: int):
        """啟動熔斷"""
        self.state.circuit_breaker_active = True
        self.state.circuit_breaker_until = int(time.time() * 1000) + minutes * 60 * 1000
        # 重置攻擊性
        self.state.leverage_adjustment = 0.5
        self.state.risk_adjustment = 0.5

    # ============================================================
    # 績效報告
    # ============================================================

    def generate_performance_report(self) -> str:
        """生成績效報告（推播用）"""
        trades = self.state.trades
        if not trades:
            return "📊 尚無交易記錄"

        total = len(trades)
        winners = [t for t in trades if t.is_winner]
        losers = [t for t in trades if not t.is_winner]
        total_pnl = sum(t.pnl_usd for t in trades)

        wr = len(winners) / total * 100 if total > 0 else 0
        avg_win = sum(t.pnl_usd for t in winners) / len(winners) if winners else 0
        avg_loss = sum(t.pnl_usd for t in losers) / len(losers) if losers else 0
        avg_rr_win = sum(t.rr_achieved for t in winners) / len(winners) if winners else 0
        best_trade = max(trades, key=lambda t: t.pnl_usd)
        worst_trade = min(trades, key=lambda t: t.pnl_usd)

        lines = [
            f"📊 OPENCLAW 績效報告",
            f"━━━━━━━━━━━━━━━━━━",
            f"總交易: {total} 筆",
            f"勝率: {wr:.1f}%",
            f"總盈虧: {'+'if total_pnl>=0 else ''}{total_pnl:,.2f} USD",
            f"",
            f"平均獲利: +{avg_win:,.2f} USD",
            f"平均虧損: {avg_loss:,.2f} USD",
            f"平均 RR (獲利): 1:{avg_rr_win:.1f}",
            f"",
            f"最佳交易: +{best_trade.pnl_usd:,.2f} USD (1:{best_trade.rr_achieved:.1f})",
            f"最差交易: {worst_trade.pnl_usd:,.2f} USD",
            f"最大連虧: {self.state.max_consecutive_losses} 次",
            f"",
            f"📈 Killzone 表現:",
        ]

        for kz, stats in sorted(self.state.killzone_stats.items()):
            kz_wr = stats['wins'] / stats['total'] * 100 if stats['total'] > 0 else 0
            lines.append(f"  {kz}: {kz_wr:.0f}% ({stats['wins']}/{stats['total']})")

        lines.extend([
            f"",
            f"📈 POI 類型表現:",
        ])
        for poi, stats in sorted(self.state.poi_type_stats.items()):
            poi_wr = stats['wins'] / stats['total'] * 100 if stats['total'] > 0 else 0
            lines.append(f"  {poi}: {poi_wr:.0f}% ({stats['wins']}/{stats['total']})")

        lines.extend([
            f"",
            f"⚙️ 當前調整:",
            f"  槓桿乘數: {self.state.leverage_adjustment:.2f}x",
            f"  風險乘數: {self.state.risk_adjustment:.2f}x",
            f"  連勝: {self.state.consecutive_wins} / 連敗: {self.state.consecutive_losses}",
            f"━━━━━━━━━━━━━━━━━━",
        ])

        return "\n".join(lines)

    # ============================================================
    # 持久化
    # ============================================================

    def save_state(self, filepath: str):
        """存儲狀態到 JSON"""
        data = asdict(self.state)
        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def load_state(self, filepath: str):
        """從 JSON 載入狀態"""
        try:
            with open(filepath, 'r') as f:
                data = json.load(f)
            # 重建 TradeRecord 物件
            trades = [TradeRecord(**t) for t in data.pop('trades', [])]
            self.state = AdaptiveState(trades=trades, **data)
        except FileNotFoundError:
            self.state = AdaptiveState()
        except Exception as e:
            print(f"載入狀態失敗: {e}, 使用空白狀態")
            self.state = AdaptiveState()
