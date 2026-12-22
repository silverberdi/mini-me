import {
  CellStyleModule,
  ClientSideRowModelModule,
  LocaleModule,
  ModuleRegistry,
  PaginationModule,
  TextFilterModule,
  colorSchemeDarkBlue,
  themeQuartz,
  type ColDef,
} from 'ag-grid-community';

ModuleRegistry.registerModules([
  ClientSideRowModelModule,
  PaginationModule,
  TextFilterModule,
  CellStyleModule,
  LocaleModule,
]);

export const minimeAgGridTheme = themeQuartz
  .withPart(colorSchemeDarkBlue)
  .withParams({
    backgroundColor: 'rgba(15, 23, 42, 0.72)',
    foregroundColor: '#e2e8f0',
    headerBackgroundColor: 'rgba(15, 23, 42, 0.95)',
    headerTextColor: '#94a3b8',
    headerFontSize: 11,
    headerFontWeight: 600,
    oddRowBackgroundColor: 'rgba(30, 41, 59, 0.25)',
    rowHoverColor: 'rgba(56, 189, 248, 0.08)',
    selectedRowBackgroundColor: 'rgba(56, 189, 248, 0.14)',
    borderColor: 'rgba(51, 65, 85, 0.65)',
    accentColor: '#38bdf8',
    chromeBackgroundColor: 'rgba(15, 23, 42, 0.96)',
    menuBackgroundColor: '#0f172a',
    menuTextColor: '#e2e8f0',
    menuBorder: { color: '#334155', width: 1 },
    inputBackgroundColor: '#020617',
    inputBorder: { color: '#334155', width: 1 },
    inputFocusBorder: { color: '#38bdf8', width: 1 },
    wrapperBorderRadius: 0,
    borderRadius: 8,
    fontSize: 13,
    rowHeight: 48,
    headerHeight: 42,
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
  });

export const MINIME_AG_GRID_DEFAULT_COL_DEF: ColDef = {
  sortable: true,
  resizable: true,
  suppressMovable: true,
  minWidth: 120,
};

export const MINIME_AG_GRID_LOCALE_ES: Record<string, string> = {
  page: 'Página',
  more: 'Más',
  to: 'a',
  of: 'de',
  next: 'Siguiente',
  last: 'Última',
  first: 'Primera',
  previous: 'Anterior',
  loadingOoo: 'Cargando…',
  noRowsToShow: 'No se encontraron ejecuciones registradas.',
  filterOoo: 'Filtrar…',
  equals: 'Igual a',
  notEqual: 'Distinto de',
  contains: 'Contiene',
  notContains: 'No contiene',
  startsWith: 'Empieza con',
  endsWith: 'Termina con',
  blank: 'Vacío',
  notBlank: 'No vacío',
  andCondition: 'Y',
  orCondition: 'O',
  applyFilter: 'Aplicar',
  resetFilter: 'Restablecer',
  clearFilter: 'Limpiar',
  cancelFilter: 'Cancelar',
  pageSizeSelectorLabel: 'Registros:',
};
