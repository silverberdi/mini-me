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
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  Legend,
  LinearScale,
  Tooltip,
  type ChartConfiguration,
} from 'chart.js';

Chart.register(BarController, BarElement, CategoryScale, LinearScale, Tooltip, Legend);

export interface StackedBarDataset {
  label: string;
  data: number[];
  backgroundColor: string;
}

@Component({
  selector: 'app-stacked-bar-chart',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="space-y-2">
      <div class="relative h-64 w-full">
        <canvas
          #chartCanvas
          tabindex="0"
          role="img"
          [attr.aria-label]="ariaLabel"
          (keydown)="onCanvasKeydown($event)"
          class="h-full w-full focus:outline-none focus:ring-2 focus:ring-amber-500/60 rounded-lg"
        ></canvas>
      </div>

      <div *ngIf="labels.length > 0" class="flex flex-wrap items-center gap-1.5" role="group" [attr.aria-label]="selectionLabel">
        <button
          *ngFor="let label of labels"
          type="button"
          (click)="selectBucket(label)"
          [attr.aria-pressed]="selectedBucket === label"
          [ngClass]="selectedBucket === label
            ? 'bg-amber-500 text-slate-950 font-semibold border-amber-400'
            : 'bg-slate-900 text-slate-300 border-slate-700 hover:border-slate-500'"
          class="px-2 py-1 rounded text-[11px] font-mono border transition-colors cursor-pointer"
        >
          {{ label }}
        </button>
      </div>

      <table class="sr-only" [attr.aria-label]="ariaLabel + ' (alternativa textual)'">
        <thead>
          <tr>
            <th>{{ axisHeader }}</th>
            <th *ngFor="let ds of datasets">{{ ds.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr *ngFor="let label of labels; let i = index">
            <td>{{ label }}</td>
            <td *ngFor="let ds of datasets">{{ valueMode === 'minutes_run' ? (ds.data[i] ?? 0) + ' min-run' : (ds.data[i] ?? 0) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  `,
})
export class StackedBarChartComponent implements AfterViewInit, OnChanges, OnDestroy {
  @ViewChild('chartCanvas', { static: true }) private canvasRef?: ElementRef<HTMLCanvasElement>;

  @Input() labels: string[] = [];
  @Input() datasets: StackedBarDataset[] = [];
  @Input() selectedBucket: string | null = null;
  @Input() valueMode: 'usd' | 'minutes_run' = 'usd';
  @Input() selectionLabel = 'Seleccionar período';
  @Input() axisHeader = 'Período';
  @Input() ariaLabel = 'Gráfica de barras apiladas';
  @Output() readonly bucketSelected = new EventEmitter<string | null>();

  private chart: Chart<'bar', number[], string> | null = null;

  ngAfterViewInit(): void {
    const canvas = this.canvasRef?.nativeElement;
    if (!canvas || typeof canvas.getContext !== 'function') return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const config: ChartConfiguration<'bar', number[], string> = {
      type: 'bar',
      data: {
        labels: [...this.labels],
        datasets: this.datasets.map((ds) => ({
          label: ds.label,
          data: [...ds.data],
          backgroundColor: ds.backgroundColor,
          stack: 'settled-cost',
        })),
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: 'index', intersect: false },
        onClick: (_event, elements) => {
          if (!elements.length) return;
          const idx = elements[0].index;
          const bucket = this.labels[idx];
          if (bucket) this.selectBucket(bucket);
        },
        plugins: {
          legend: {
            position: 'bottom',
            labels: { color: '#cbd5e1', boxWidth: 12, font: { size: 11 } },
          },
          tooltip: {
            callbacks: {
              label: (context) => {
                const raw = context.parsed.y ?? 0;
                if (this.valueMode === 'minutes_run') {
                  return `${context.dataset.label}: ${Number(raw).toFixed(2)} min-run`;
                }
                return `${context.dataset.label}: $${Number(raw).toFixed(4)} USD`;
              },
            },
          },
        },
        scales: {
          x: {
            stacked: true,
            ticks: { color: '#94a3b8', maxRotation: 0, autoSkip: true },
            grid: { color: 'rgba(148, 163, 184, 0.1)' },
          },
          y: {
            stacked: true,
            beginAtZero: true,
            ticks: {
              color: '#94a3b8',
              callback: (value) => (this.valueMode === 'minutes_run' ? `${value} min-run` : `$${value}`),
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
    if (changes['labels'] || changes['datasets']) {
      this.chart.data.labels = [...this.labels];
      this.chart.data.datasets = this.datasets.map((ds) => ({
        label: ds.label,
        data: [...ds.data],
        backgroundColor: ds.backgroundColor,
        stack: 'settled-cost',
      }));
      this.chart.update('none');
    }
  }

  ngOnDestroy(): void {
    this.chart?.destroy();
    this.chart = null;
  }

  selectBucket(bucket: string): void {
    const next = this.selectedBucket === bucket ? null : bucket;
    this.bucketSelected.emit(next);
  }

  onCanvasKeydown(event: KeyboardEvent): void {
    if (!this.labels.length) return;
    const currentIndex = this.selectedBucket ? this.labels.indexOf(this.selectedBucket) : -1;
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      const next = this.labels[Math.min(this.labels.length - 1, currentIndex + 1)];
      this.bucketSelected.emit(next);
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      const prevIndex = currentIndex <= 0 ? 0 : currentIndex - 1;
      this.bucketSelected.emit(this.labels[prevIndex]);
    } else if (event.key === 'Escape') {
      this.bucketSelected.emit(null);
    }
  }
}
