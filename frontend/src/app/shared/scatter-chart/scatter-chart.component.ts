import { CommonModule } from '@angular/common';
import {
  AfterViewInit,
  Component,
  ElementRef,
  EventEmitter,
  Input,
  OnChanges,
  OnDestroy,
  Output,
  SimpleChanges,
  ViewChild,
} from '@angular/core';
import {
  Chart,
  Legend,
  LinearScale,
  PointElement,
  ScatterController,
  Tooltip,
  type ChartConfiguration,
  type PointStyle,
} from 'chart.js';
import type { ConfigurationComparisonPoint, VerificationVerdict } from '../../core/models';

Chart.register(ScatterController, PointElement, LinearScale, Tooltip, Legend);

interface VerdictStyle {
  label: string;
  color: string;
  pointStyle: PointStyle;
}

const VERDICT_STYLES: Record<VerificationVerdict, VerdictStyle> = {
  approved_first_pass: {
    label: 'Aprobó a la primera',
    color: '#34d399',
    pointStyle: 'circle',
  },
  approved_after_rework: {
    label: 'Aprobó tras retrabajo',
    color: '#38bdf8',
    pointStyle: 'triangle',
  },
  rejected: {
    label: 'No aprobó',
    color: '#fb7185',
    pointStyle: 'rectRot',
  },
  no_verdict: {
    label: 'Sin veredicto',
    color: '#fbbf24',
    pointStyle: 'crossRot',
  },
};

const VERDICT_ORDER: VerificationVerdict[] = [
  'approved_first_pass',
  'approved_after_rework',
  'rejected',
  'no_verdict',
];

interface ScatterDatum {
  x: number;
  y: number;
  point: ConfigurationComparisonPoint;
}

@Component({
  selector: 'app-scatter-chart',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="space-y-3" [attr.data-testid]="testId">
      <div class="relative h-64 w-full">
        <canvas
          #chartCanvas
          tabindex="0"
          role="img"
          [attr.aria-label]="ariaLabel"
          class="h-full w-full focus:outline-none focus:ring-2 focus:ring-sky-500/60 rounded-lg"
        ></canvas>
      </div>

      <div class="flex flex-wrap items-center gap-3 text-xs text-slate-300" aria-label="Leyenda de veredictos de Verificación">
        <span *ngFor="let item of legendItems" class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md border border-slate-800 bg-slate-900/60">
          <span class="font-mono font-bold" [style.color]="item.color">{{ item.symbol }}</span>
          <span>{{ item.label }}</span>
        </span>
      </div>

      <table class="sr-only" [attr.aria-label]="ariaLabel + ' (alternativa textual)'">
        <thead>
          <tr>
            <th>Run</th>
            <th>Configuración efectiva</th>
            <th>Duración (min)</th>
            <th>Costo (USD)</th>
            <th>Veredicto</th>
          </tr>
        </thead>
        <tbody>
          <tr *ngFor="let p of points">
            <td>{{ p.run_id }}</td>
            <td>{{ p.config_label }}</td>
            <td>{{ p.duration_minutes }} min</td>
            <td>&#36;{{ p.cost_usd_text }}</td>
            <td>{{ p.verdict_label }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  `,
})
export class ScatterChartComponent implements AfterViewInit, OnChanges, OnDestroy {
  @ViewChild('chartCanvas', { static: true }) private canvasRef?: ElementRef<HTMLCanvasElement>;

  @Input() points: ConfigurationComparisonPoint[] = [];
  @Input() selectedRunId: string | null = null;
  @Input() testId = 'config-comparison-scatter-canvas';
  @Input() ariaLabel = 'Gráfica de dispersión: duración total vs costo liquidado y veredicto de Verificación';
  @Output() readonly runSelected = new EventEmitter<string | null>();

  readonly legendItems = [
    { verdict: 'approved_first_pass', label: VERDICT_STYLES.approved_first_pass.label, color: VERDICT_STYLES.approved_first_pass.color, symbol: '●' },
    { verdict: 'approved_after_rework', label: VERDICT_STYLES.approved_after_rework.label, color: VERDICT_STYLES.approved_after_rework.color, symbol: '▲' },
    { verdict: 'rejected', label: VERDICT_STYLES.rejected.label, color: VERDICT_STYLES.rejected.color, symbol: '◆' },
    { verdict: 'no_verdict', label: VERDICT_STYLES.no_verdict.label, color: VERDICT_STYLES.no_verdict.color, symbol: '✕' },
  ];

  private chart: Chart<'scatter', ScatterDatum[]> | null = null;

  ngAfterViewInit(): void {
    const canvas = this.canvasRef?.nativeElement;
    if (!canvas || typeof canvas.getContext !== 'function') return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const config: ChartConfiguration<'scatter', ScatterDatum[]> = {
      type: 'scatter',
      data: {
        datasets: this.buildDatasets(),
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        onClick: (_event, elements) => {
          if (!elements.length || !this.chart) return;
          const el = elements[0];
          const ds = this.chart.data.datasets[el.datasetIndex];
          const datum = ds?.data[el.index] as ScatterDatum | undefined;
          if (datum?.point?.run_id) {
            this.runSelected.emit(
              this.selectedRunId === datum.point.run_id ? null : datum.point.run_id,
            );
          }
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (context) => {
                const datum = context.raw as ScatterDatum | undefined;
                if (!datum?.point) return '';
                const p = datum.point;
                return `${p.run_id} (${p.config_label}): ${p.duration_minutes} min · $${p.cost_usd_text} USD · ${p.verdict_label}`;
              },
            },
          },
        },
        scales: {
          x: {
            type: 'linear',
            beginAtZero: true,
            title: { display: true, text: 'Duración total observada (min)', color: '#94a3b8' },
            ticks: { color: '#94a3b8', callback: (v) => `${v}m` },
            grid: { color: 'rgba(148, 163, 184, 0.1)' },
          },
          y: {
            type: 'linear',
            beginAtZero: true,
            title: { display: true, text: 'Costo liquidado (USD)', color: '#94a3b8' },
            ticks: { color: '#94a3b8', callback: (v) => `$${v}` },
            grid: { color: 'rgba(148, 163, 184, 0.12)' },
          },
        },
      },
    };
    this.chart = new Chart(ctx, config);
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (!this.chart) return;
    if (changes['points'] || changes['selectedRunId']) {
      this.chart.data.datasets = this.buildDatasets();
      this.chart.update('none');
    }
  }

  ngOnDestroy(): void {
    this.chart?.destroy();
    this.chart = null;
  }

  private buildDatasets() {
    return VERDICT_ORDER.map((verdict) => {
      const style = VERDICT_STYLES[verdict];
      const matching = this.points
        .filter((p) => p.verdict === verdict)
        .map((p): ScatterDatum => ({ x: p.duration_minutes, y: p.cost_usd, point: p }));
      return {
        label: style.label,
        data: matching,
        backgroundColor: style.color,
        borderColor: style.color,
        pointStyle: style.pointStyle,
        pointRadius: matching.map((d) => (d.point.run_id === this.selectedRunId ? 8 : 6)),
        pointHoverRadius: 9,
        borderWidth: 2,
      };
    });
  }
}
