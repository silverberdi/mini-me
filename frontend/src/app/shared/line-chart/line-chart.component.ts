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
  CategoryScale,
  Chart,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
  type ChartConfiguration,
} from 'chart.js';

Chart.register(LineController, LineElement, PointElement, CategoryScale, LinearScale, Tooltip, Legend);

export interface LineChartDataset {
  seriesId: string;
  label: string;
  data: (number | null)[];
  borderColor: string;
}

@Component({
  selector: 'app-line-chart',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="space-y-2" [attr.data-testid]="testId">
      <div class="relative h-56 w-full">
        <canvas
          #chartCanvas
          tabindex="0"
          role="img"
          [attr.aria-label]="ariaLabel"
          (keydown)="onCanvasKeydown($event)"
          class="h-full w-full focus:outline-none focus:ring-2 focus:ring-emerald-500/60 rounded-lg"
        ></canvas>
      </div>

      <div *ngIf="labels.length > 0" class="flex flex-wrap items-center gap-1.5" role="group" aria-label="Seleccionar punto de autonomía">
        <button
          *ngFor="let label of labels"
          type="button"
          (click)="selectTimestamp(label)"
          [attr.aria-pressed]="selectedTimestamp === label"
          [ngClass]="selectedTimestamp === label
            ? 'bg-emerald-500 text-slate-950 font-semibold border-emerald-400'
            : 'bg-slate-900 text-slate-300 border-slate-700 hover:border-slate-500'"
          class="px-2 py-0.5 rounded text-[11px] font-mono border transition-colors cursor-pointer"
        >
          {{ label }}
        </button>
      </div>

      <table class="sr-only" [attr.aria-label]="ariaLabel + ' (alternativa textual)'">
        <thead>
          <tr>
            <th>Período</th>
            <th *ngFor="let ds of datasets">{{ ds.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr *ngFor="let label of labels; let i = index">
            <td>{{ label }}</td>
            <td *ngFor="let ds of datasets">{{ ds.data[i] === null || ds.data[i] === undefined ? 'Sin datos' : ds.data[i] + unit }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  `,
})
export class LineChartComponent implements AfterViewInit, OnChanges, OnDestroy {
  @ViewChild('chartCanvas', { static: true }) private canvasRef?: ElementRef<HTMLCanvasElement>;

  @Input() labels: string[] = [];
  @Input() datasets: LineChartDataset[] = [];
  @Input() selectedTimestamp: string | null = null;
  @Input() unit = '%';
  @Input() yMax: number | null = 100;
  @Input() testId = 'autonomy-line-chart-panel';
  @Input() ariaLabel = 'Gráfica de líneas de Calidad / Autonomía';
  @Output() readonly timestampSelected = new EventEmitter<string | null>();

  private chart: Chart<'line', (number | null)[], string> | null = null;

  ngAfterViewInit(): void {
    const canvas = this.canvasRef?.nativeElement;
    if (!canvas || typeof canvas.getContext !== 'function') return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const config: ChartConfiguration<'line', (number | null)[], string> = {
      type: 'line',
      data: {
        labels: [...this.labels],
        datasets: this.mapDatasets(),
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: 'index', intersect: false },
        onClick: (_event, elements) => {
          if (!elements.length) return;
          const ts = this.labels[elements[0].index];
          if (ts) this.selectTimestamp(ts);
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (context) => {
                const raw = context.parsed.y;
                if (raw === null || raw === undefined) return `${context.dataset.label}: Sin datos`;
                return `${context.dataset.label}: ${raw}${this.unit}`;
              },
            },
          },
        },
        scales: {
          x: {
            ticks: { color: '#94a3b8', maxRotation: 0, autoSkip: true },
            grid: { color: 'rgba(148, 163, 184, 0.1)' },
          },
          y: {
            beginAtZero: true,
            min: 0,
            ...(this.yMax !== null ? { max: this.yMax } : {}),
            ticks: {
              color: '#94a3b8',
              ...(this.yMax === 100 ? { stepSize: 50 } : {}),
              callback: (value) => `${value}${this.unit}`,
            },
            grid: { color: 'rgba(148, 163, 184, 0.12)' },
          },
        },
      },
    };
    this.chart = new Chart(ctx, config);
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (!this.chart) return;
    if (changes['labels'] || changes['datasets'] || changes['unit'] || changes['yMax']) {
      this.chart.data.labels = [...this.labels];
      this.chart.data.datasets = this.mapDatasets();
      const yScale = this.chart.options.scales?.['y'] as Record<string, unknown> | undefined;
      if (yScale) {
        if (this.yMax !== null) yScale['max'] = this.yMax;
        else delete yScale['max'];
      }
      this.chart.update('none');
    }
  }

  ngOnDestroy(): void {
    this.chart?.destroy();
    this.chart = null;
  }

  selectTimestamp(ts: string): void {
    this.timestampSelected.emit(this.selectedTimestamp === ts ? null : ts);
  }

  onCanvasKeydown(event: KeyboardEvent): void {
    if (!this.labels.length) return;
    const currentIndex = this.selectedTimestamp ? this.labels.indexOf(this.selectedTimestamp) : -1;
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      this.timestampSelected.emit(this.labels[Math.min(this.labels.length - 1, currentIndex + 1)]);
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      const prevIndex = currentIndex <= 0 ? 0 : currentIndex - 1;
      this.timestampSelected.emit(this.labels[prevIndex]);
    } else if (event.key === 'Escape') {
      this.timestampSelected.emit(null);
    }
  }

  private mapDatasets() {
    return this.datasets.map((ds) => ({
      label: ds.label,
      data: [...ds.data],
      borderColor: ds.borderColor,
      backgroundColor: ds.borderColor,
      borderWidth: 2.5,
      pointRadius: 4,
      pointHoverRadius: 6,
      spanGaps: false,
      tension: 0,
    }));
  }
}
