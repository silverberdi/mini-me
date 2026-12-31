import {
  Component,
  Input,
  Output,
  EventEmitter,
  ElementRef,
  HostListener,
  ViewChild,
  ChangeDetectionStrategy,
  OnDestroy,
  ChangeDetectorRef,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

export interface ModelOption {
  id: string;
  label: string;
  agent: string;
  effort: string;
  group: string;
  provider_id: string;
  harness_id: string;
  route?: string;
  variants?: Record<string, string>;
}

@Component({
  selector: 'app-model-combobox',
  standalone: true,
  imports: [CommonModule, FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="relative w-full min-w-0" (keydown)="handleKeydown($event)">
      <label *ngIf="label" [for]="inputId" class="block text-slate-400 mb-1 text-[11px] font-medium">
        {{ label }}
      </label>

      <!-- Combobox Trigger Button -->
      <button
        #triggerButton
        type="button"
        [id]="inputId"
        role="combobox"
        [attr.aria-expanded]="isOpen"
        aria-haspopup="listbox"
        [attr.aria-controls]="listboxId"
        [disabled]="disabled"
        (click)="toggleOpen()"
        class="w-full bg-slate-800 border border-slate-700 hover:border-slate-600 rounded-xl px-2.5 py-2 text-left text-white focus:outline-none focus:border-sky-500 font-mono text-[11px] flex items-center justify-between transition-colors disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
      >
        <span class="truncate pr-2" [class.text-slate-500]="!selectedModel" [attr.title]="selectedLabel">
          {{ selectedLabel }}
        </span>
        <svg
          class="w-3.5 h-3.5 text-slate-400 shrink-0 transition-transform duration-150"
          [class.rotate-180]="isOpen"
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
        >
          <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      <!-- Dropdown Popup -->
      <div
        *ngIf="isOpen"
        [id]="listboxId"
        role="listbox"
        [ngStyle]="dropdownStyle"
        class="fixed z-[70] bg-slate-900 border border-slate-700/80 rounded-xl shadow-2xl p-2 overflow-hidden flex flex-col backdrop-blur-md animate-fade-in"
      >
        <!-- Search Input -->
        <div class="relative mb-1.5 shrink-0">
          <input
            #searchInput
            type="text"
            [(ngModel)]="searchQuery"
            (ngModelChange)="onSearchChange()"
            placeholder="Buscar por proveedor o modelo…"
            class="w-full bg-slate-950 border border-slate-800 rounded-lg pl-7 pr-2.5 py-1.5 text-white placeholder-slate-500 focus:outline-none focus:border-sky-500 font-mono text-[11px]"
          />
          <svg
            class="w-3.5 h-3.5 text-slate-500 absolute left-2 top-2 pointer-events-none"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
          </svg>
        </div>

        <!-- Filtered Options List -->
        <div class="overflow-y-auto flex-1 space-y-0.5 pr-0.5 custom-scrollbar">
          <div
            *ngIf="filteredModels.length === 0"
            class="p-2 text-center text-slate-500 text-[11px] font-mono"
          >
            {{ loading ? 'Cargando modelos…' : 'No se encontraron modelos' }}
          </div>

          <button
            *ngFor="let m of filteredModels; let idx = index"
            type="button"
            role="option"
            [attr.aria-selected]="isSelected(m)"
            (click)="selectModel(m)"
            (mouseenter)="highlightedIndex = idx"
            [attr.title]="m.label + ' (' + m.group + ')'"
            [ngClass]="{
              'bg-sky-500/20 border-sky-500/30 text-sky-200': idx === highlightedIndex,
              'border-transparent text-slate-300 hover:bg-slate-800/80': idx !== highlightedIndex
            }"
            class="w-full text-left px-2.5 py-1.5 rounded-lg text-[11px] font-mono flex items-center justify-between cursor-pointer border transition-colors"
          >
            <div class="pr-2 min-w-0">
              <span class="font-medium text-slate-200 block truncate" [class.text-sky-300]="isSelected(m)">
                {{ m.label }}
              </span>
              <span class="block text-[10px] text-slate-400 truncate">
                {{ m.group }}
              </span>
            </div>
            <span *ngIf="isSelected(m)" class="text-sky-400 shrink-0 text-xs">✓</span>
          </button>
        </div>
      </div>
    </div>
  `,
  styles: [
    `
      .custom-scrollbar::-webkit-scrollbar {
        width: 4px;
      }
      .custom-scrollbar::-webkit-scrollbar-track {
        background: transparent;
      }
      .custom-scrollbar::-webkit-scrollbar-thumb {
        background: #334155;
        border-radius: 2px;
      }
    `,
  ],
})
export class ModelComboboxComponent implements OnDestroy {
  @Input() label: string = '';
  @Input() inputId: string = 'model-combobox-' + Math.random().toString(36).substring(2, 9);
  @Input() modelValue: string = '';
  @Input() models: ModelOption[] = [];
  @Input() loading: boolean = false;
  @Input() disabled: boolean = false;

  @Output() modelValueChange = new EventEmitter<string>();

  @ViewChild('triggerButton') triggerButton?: ElementRef<HTMLButtonElement>;
  @ViewChild('searchInput') searchInput?: ElementRef<HTMLInputElement>;

  isOpen = false;
  searchQuery = '';
  highlightedIndex = 0;
  listboxId = 'listbox-' + Math.random().toString(36).substring(2, 9);
  dropdownStyle: Record<string, string> = {};

  private readonly onViewportChangeBound = () => {
    if (this.isOpen) {
      this.updateDropdownPosition();
      this.cdr.markForCheck();
    }
  };

  constructor(
    private elementRef: ElementRef,
    private cdr: ChangeDetectorRef,
  ) {}

  ngOnDestroy(): void {
    this.detachViewportListeners();
  }

  isSelected(m: ModelOption): boolean {
    return (
      m.id === this.modelValue ||
      (m.variants !== undefined && Object.values(m.variants).includes(this.modelValue))
    );
  }

  get selectedModel(): ModelOption | undefined {
    return this.models.find(
      m =>
        m.id === this.modelValue ||
        (m.variants !== undefined && Object.values(m.variants).includes(this.modelValue))
    );
  }

  get selectedLabel(): string {
    if (this.selectedModel) {
      return this.selectedModel.label;
    }
    if (this.modelValue) {
      return this.modelValue;
    }
    return 'Seleccionar modelo…';
  }

  get filteredModels(): ModelOption[] {
    const q = this.searchQuery.trim().toLowerCase();
    if (!q) return this.models;
    return this.models.filter(
      m =>
        m.label.toLowerCase().includes(q) ||
        m.id.toLowerCase().includes(q) ||
        m.provider_id.toLowerCase().includes(q) ||
        m.group.toLowerCase().includes(q)
    );
  }

  toggleOpen() {
    if (this.disabled) return;
    this.isOpen = !this.isOpen;
    if (this.isOpen) {
      this.searchQuery = '';
      this.highlightedIndex = 0;
      this.updateDropdownPosition();
      this.attachViewportListeners();
      setTimeout(() => {
        this.updateDropdownPosition();
        this.searchInput?.nativeElement.focus();
        this.cdr.markForCheck();
      }, 0);
    } else {
      this.detachViewportListeners();
    }
  }

  close() {
    this.isOpen = false;
    this.detachViewportListeners();
  }

  private attachViewportListeners(): void {
    if (typeof window === 'undefined') return;
    window.addEventListener('resize', this.onViewportChangeBound);
    window.addEventListener('scroll', this.onViewportChangeBound, true);
  }

  private detachViewportListeners(): void {
    if (typeof window === 'undefined') return;
    window.removeEventListener('resize', this.onViewportChangeBound);
    window.removeEventListener('scroll', this.onViewportChangeBound, true);
  }

  private updateDropdownPosition(): void {
    const trigger = this.triggerButton?.nativeElement;
    if (!trigger || typeof window === 'undefined') return;
    const rect = trigger.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const margin = 12;
    const gap = 4;
    const width = Math.min(Math.max(rect.width, 320), 480, Math.max(240, vw - margin * 2));
    const left = Math.max(margin, Math.min(rect.left, vw - width - margin));
    const spaceBelow = vh - rect.bottom - margin;
    const spaceAbove = rect.top - margin;
    const openUpward = spaceBelow < 220 && spaceAbove > spaceBelow;
    const availableSpace = Math.max(150, (openUpward ? spaceAbove : spaceBelow) - gap);
    const maxHeight = Math.min(320, availableSpace);

    this.dropdownStyle = {
      left: `${Math.round(left)}px`,
      width: `${Math.round(width)}px`,
      maxHeight: `${Math.round(maxHeight)}px`,
      top: openUpward ? 'auto' : `${Math.round(rect.bottom + gap)}px`,
      bottom: openUpward ? `${Math.round(vh - rect.top + gap)}px` : 'auto',
    };
  }

  selectModel(model: ModelOption) {
    this.modelValue = model.id;
    this.modelValueChange.emit(model.id);
    this.close();
  }

  onSearchChange() {
    this.highlightedIndex = 0;
  }

  handleKeydown(event: KeyboardEvent) {
    if (!this.isOpen) {
      if (event.key === 'ArrowDown' || event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        this.toggleOpen();
      }
      return;
    }

    const count = this.filteredModels.length;

    switch (event.key) {
      case 'ArrowDown':
        event.preventDefault();
        if (count > 0) {
          this.highlightedIndex = (this.highlightedIndex + 1) % count;
        }
        break;
      case 'ArrowUp':
        event.preventDefault();
        if (count > 0) {
          this.highlightedIndex = (this.highlightedIndex - 1 + count) % count;
        }
        break;
      case 'Enter':
        event.preventDefault();
        if (count > 0 && this.filteredModels[this.highlightedIndex]) {
          this.selectModel(this.filteredModels[this.highlightedIndex]);
        }
        break;
      case 'Escape':
        event.preventDefault();
        this.close();
        break;
      case 'Tab':
        this.close();
        break;
    }
  }

  @HostListener('document:click', ['$event'])
  onClickOutside(event: MouseEvent) {
    if (!this.elementRef.nativeElement.contains(event.target)) {
      this.close();
    }
  }
}
