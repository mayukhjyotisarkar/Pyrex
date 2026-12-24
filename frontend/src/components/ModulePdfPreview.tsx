import {
  CheckCircle2,
  Download,
  FastForward,
  FileText,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { GlobalWorkerOptions, getDocument } from 'pdfjs-dist';
import type { PDFDocumentProxy } from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTheme } from '../context/useTheme';
import { fetchModulePdfBytes } from '../services/api';
import {
  getModulePdfProgress,
  markModuleTheoryExplored,
  saveModulePdfProgress,
} from '../utils/theoryProgress';
import { PixelHourglassLoader } from './LottieWidgets';

GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

interface PageSize {
  width: number;
  height: number;
}

interface ModulePdfPreviewProps {
  moduleId: number;
  moduleTitle: string;
  pdfFilename?: string;
  onSkipTheory?: () => void;
  skipLabel?: string;
  onProgressChange?: (scrollPct: number, maxReadPct: number) => void;
  onExplored?: (moduleId: number) => void;
}

/**
 * Renders the actual uploaded source module PDF page-by-page using PDF.js inside a scrollable
 * viewport. Pre-measures exact page dimensions for an instant, jitter-free live reading progress
 * bar that follows scroll position, and lazily renders visible pages at high DPI.
 */
export function ModulePdfPreview({
  moduleId,
  moduleTitle,
  pdfFilename,
  onSkipTheory,
  skipLabel = 'Skip Theory',
  onProgressChange,
  onExplored,
}: ModulePdfPreviewProps) {
  const { isLight } = useTheme();
  const scrollRef = useRef<HTMLDivElement>(null);
  const canvasRefs = useRef<(HTMLCanvasElement | null)[]>([]);
  const pageBoxRefs = useRef<(HTMLDivElement | null)[]>([]);
  const renderedZoomRef = useRef<Record<number, number>>({});
  const renderingPagesRef = useRef<Set<number>>(new Set());
  const rafRef = useRef<number | null>(null);
  const rawBytesRef = useRef<ArrayBuffer | null>(null);

  const [pdfDoc, setPdfDoc] = useState<PDFDocumentProxy | null>(null);
  const [pageSizes, setPageSizes] = useState<PageSize[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1.0);
  const [containerWidth, setContainerWidth] = useState(760);

  const [scrollPct, setScrollPct] = useState(0);
  const [maxReadPct, setMaxReadPct] = useState(() => getModulePdfProgress(moduleId));
  const [currentPage, setCurrentPage] = useState(1);

  const pageCount = pageSizes.length;

  // Fetch & parse the actual original uploaded PDF whenever moduleId changes
  useEffect(() => {
    let active = true;
    let loadingTask: ReturnType<typeof getDocument> | null = null;

    setLoading(true);
    setError(null);
    setPdfDoc(null);
    setPageSizes([]);
    setScrollPct(0);
    setCurrentPage(1);
    setMaxReadPct(getModulePdfProgress(moduleId));
    canvasRefs.current = [];
    pageBoxRefs.current = [];
    renderedZoomRef.current = {};
    renderingPagesRef.current.clear();
    rawBytesRef.current = null;

    fetchModulePdfBytes(moduleId)
      .then(async (buffer) => {
        if (!active) return;
        rawBytesRef.current = buffer.slice(0);
        loadingTask = getDocument({ data: new Uint8Array(buffer) });
        const loadedDoc = await loadingTask.promise;
        if (!active) {
          void loadingTask.destroy();
          return;
        }

        // Pre-measure every page's natural aspect ratio (fast metadata lookup)
        const dims: PageSize[] = [];
        for (let p = 1; p <= loadedDoc.numPages; p += 1) {
          const pg = await loadedDoc.getPage(p);
          const vp = pg.getViewport({ scale: 1 });
          dims.push({ width: vp.width, height: vp.height });
        }
        if (!active) {
          void loadingTask.destroy();
          return;
        }

        setPdfDoc(loadedDoc);
        setPageSizes(dims);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Unable to preview the uploaded PDF.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      if (loadingTask) {
        void loadingTask.destroy();
      }
    };
  }, [moduleId]);

  const computeScrollProgress = useCallback(() => {
    const el = scrollRef.current;
    if (!el || pageCount === 0) return;

    const maxScroll = el.scrollHeight - el.clientHeight;
    let pct = 0;
    if (maxScroll <= 4) {
      pct = 100;
    } else {
      pct = Math.max(0, Math.min(100, Math.round((el.scrollTop / maxScroll) * 100)));
    }

    const markerY = el.scrollTop + el.clientHeight * 0.35;
    let activePg = 1;
    for (let i = 0; i < pageCount; i += 1) {
      const box = pageBoxRefs.current[i];
      if (!box) continue;
      if (box.offsetTop <= markerY) {
        activePg = i + 1;
      } else {
        break;
      }
    }

    setScrollPct(pct);
    setCurrentPage(activePg);

    const best = saveModulePdfProgress(moduleId, pct);
    setMaxReadPct(best);
    onProgressChange?.(pct, best);

    if (pct >= 15) {
      markModuleTheoryExplored(moduleId);
      onExplored?.(moduleId);
    }
  }, [moduleId, pageCount, onProgressChange, onExplored]);

  // Track viewport width responsively without reading refs during render
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const measure = () => {
      const next = Math.max(300, el.clientWidth - 48);
      setContainerWidth((prev) => (Math.abs(prev - next) >= 4 ? next : prev));
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [pdfDoc, pageCount]);

  // Compute display pixel width/height for a page at the current zoom
  const getDisplaySize = useCallback(
    (natural: PageSize) => {
      const targetW = Math.floor(containerWidth * zoom);
      const scale = targetW / natural.width;
      return {
        width: targetW,
        height: Math.floor(natural.height * scale),
        scale,
      };
    },
    [containerWidth, zoom]
  );

  // Render a single page canvas on demand
  const renderPage = useCallback(
    async (pageNum: number) => {
      if (!pdfDoc) return;
      if (renderedZoomRef.current[pageNum] === zoom) return;
      if (renderingPagesRef.current.has(pageNum)) return;

      const canvas = canvasRefs.current[pageNum - 1];
      const natural = pageSizes[pageNum - 1];
      if (!canvas || !natural) return;

      renderingPagesRef.current.add(pageNum);
      try {
        const page = await pdfDoc.getPage(pageNum);
        const { width, height, scale } = getDisplaySize(natural);
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        const viewport = page.getViewport({ scale });

        canvas.width = Math.floor(width * dpr);
        canvas.height = Math.floor(height * dpr);
        canvas.style.width = `${width}px`;
        canvas.style.height = `${height}px`;

        const ctx = canvas.getContext('2d');
        if (!ctx) return;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        await page.render({ canvasContext: ctx, viewport, canvas }).promise;
        renderedZoomRef.current[pageNum] = zoom;
      } catch {
        // Ignore cancellation during zoom/module switch
      } finally {
        renderingPagesRef.current.delete(pageNum);
      }
    },
    [pdfDoc, pageSizes, zoom, getDisplaySize]
  );

  // Lazily observe pages near the scroll viewport and render them cleanly
  useEffect(() => {
    const root = scrollRef.current;
    if (!root || !pdfDoc || pageCount === 0) return;

    renderedZoomRef.current = {};
    renderingPagesRef.current.clear();

    // Immediately render the first 2 pages so page 1 is crisp right away
    void renderPage(1);
    if (pageCount >= 2) void renderPage(2);

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const pNum = Number((entry.target as HTMLElement).dataset.pageNum);
            if (pNum >= 1) {
              void renderPage(pNum);
            }
          }
        }
      },
      {
        root,
        rootMargin: '700px 0px',
        threshold: 0.01,
      }
    );

    for (let i = 0; i < pageCount; i += 1) {
      const box = pageBoxRefs.current[i];
      if (box) observer.observe(box);
    }

    computeScrollProgress();
    return () => {
      observer.disconnect();
    };
  }, [pdfDoc, pageCount, zoom, renderPage, computeScrollProgress]);

  useEffect(() => {
    return () => {
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
      }
    };
  }, []);

  const handleScroll = () => {
    if (rafRef.current !== null) return;
    rafRef.current = window.requestAnimationFrame(() => {
      rafRef.current = null;
      computeScrollProgress();
    });
  };

  const handleDownloadPdf = () => {
    if (!rawBytesRef.current) return;
    const blob = new Blob([rawBytesRef.current], { type: 'application/pdf' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = pdfFilename || `module_${moduleId}.pdf`;
    link.rel = 'noopener noreferrer';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 4000);
  };

  const isCompleted = scrollPct >= 95 || maxReadPct >= 95;

  return (
    <div className="overflow-hidden rounded-3xl border-2 border-[#263640] bg-[#131F24] shadow-xl">
      {/* Sticky Top PDF Toolbar + Live Scroll-Tracked Progress Bar */}
      <div
        className={`border-b-2 px-4 py-3.5 sm:px-5 ${
          isLight ? 'border-[#68A8E4] bg-[#D6EAFF]' : 'border-[#263640] bg-[#0F172A]'
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[#1CB0F6]/40 bg-[#1CB0F6]/15 text-[#1CB0F6]">
              <FileText className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <p className="truncate text-xs font-extrabold text-white">
                {pdfFilename || `${moduleTitle}.pdf`}
              </p>
              <p className="text-[11px] font-bold text-slate-400">
                {pageCount > 0 ? `Page ${currentPage} of ${pageCount}` : 'Loading PDF...'} •{' '}
                <span className={isCompleted ? 'text-[#89E219]' : 'text-[#1CB0F6]'}>
                  {scrollPct}% scrolled
                </span>
                {maxReadPct > scrollPct && (
                  <span className="text-slate-400"> (Furthest: {maxReadPct}%)</span>
                )}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Zoom Controls */}
            <div className="inline-flex items-center rounded-xl border border-[#334155] bg-[#131F24] p-0.5">
              <button
                type="button"
                aria-label="Zoom out PDF"
                disabled={zoom <= 0.7}
                onClick={() => setZoom((z) => Math.max(0.7, Number((z - 0.15).toFixed(2))))}
                className="rounded-lg p-1.5 text-slate-300 hover:bg-[#1E293B] hover:text-white disabled:opacity-40"
              >
                <ZoomOut className="h-3.5 w-3.5" />
              </button>
              <span className="px-2 font-code text-[11px] font-bold text-slate-300">
                {Math.round(zoom * 100)}%
              </span>
              <button
                type="button"
                aria-label="Zoom in PDF"
                disabled={zoom >= 1.75}
                onClick={() => setZoom((z) => Math.min(1.75, Number((z + 0.15).toFixed(2))))}
                className="rounded-lg p-1.5 text-slate-300 hover:bg-[#1E293B] hover:text-white disabled:opacity-40"
              >
                <ZoomIn className="h-3.5 w-3.5" />
              </button>
            </div>

            {pageCount > 0 && (
              <button
                type="button"
                onClick={handleDownloadPdf}
                className="inline-flex items-center gap-1.5 rounded-xl border border-[#334155] bg-[#131F24] px-3 py-1.5 text-xs font-extrabold text-slate-200 hover:border-[#1CB0F6] hover:text-white"
              >
                <Download className="h-3.5 w-3.5" />
                Download
              </button>
            )}

            {onSkipTheory && (
              <button
                type="button"
                onClick={() => {
                  markModuleTheoryExplored(moduleId);
                  onExplored?.(moduleId);
                  onSkipTheory();
                }}
                className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-b-4 border-[#CC7700] bg-[#FF9600] px-3.5 py-1.5 text-xs font-black uppercase text-[#0B101E] hover:brightness-105 active:border-b-0"
              >
                <FastForward className="h-3.5 w-3.5" />
                {skipLabel}
              </button>
            )}
          </div>
        </div>

        {/* Live Scroll-Following Reading Progress Bar */}
        <div className="mt-3">
          <div className="mb-1 flex items-center justify-between text-[11px] font-extrabold">
            <span className="inline-flex items-center gap-1.5 uppercase tracking-wider text-slate-300">
              {isCompleted ? (
                <>
                  <CheckCircle2 className="h-3.5 w-3.5 text-[#58CC02]" />
                  <span className="text-[#89E219]">PDF Reading Complete!</span>
                </>
              ) : (
                <span>PDF Reading Progress (follows scroll)</span>
              )}
            </span>
            <span className={isCompleted ? 'text-[#89E219]' : 'text-[#1CB0F6]'}>{scrollPct}%</span>
          </div>
          <div
            role="progressbar"
            aria-label="PDF reading progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={scrollPct}
            className="relative h-3 w-full overflow-hidden rounded-full bg-[#0B101E]"
          >
            {maxReadPct > scrollPct && (
              <div
                className="absolute inset-y-0 left-0 rounded-full bg-[#58CC02]/25 transition-all duration-150"
                style={{ width: `${maxReadPct}%` }}
              />
            )}
            <div
              className={`relative h-full rounded-full transition-[width] duration-75 ${
                isCompleted
                  ? 'bg-gradient-to-r from-[#58CC02] to-[#89E219]'
                  : 'bg-gradient-to-r from-[#1CB0F6] to-[#58CC02]'
              }`}
              style={{ width: `${Math.max(scrollPct, pageCount > 0 ? 3 : 0)}%` }}
            />
          </div>
        </div>
      </div>

      {/* Scrollable Rendered Source PDF Canvas Stack */}
      {loading ? (
        <div
          className={`flex min-h-[380px] items-center justify-center ${
            isLight ? 'bg-[#B9DCFA]' : 'bg-[#090D16]'
          }`}
        >
          <PixelHourglassLoader size={52} label="Loading Original Module PDF..." />
        </div>
      ) : error ? (
        <div
          className={`flex min-h-[260px] flex-col items-center justify-center p-8 text-center ${
            isLight ? 'bg-[#B9DCFA]' : 'bg-[#090D16]'
          }`}
        >
          <p className="font-silkscreen text-base font-bold text-rose-300">
            PDF Preview Unavailable
          </p>
          <p className="mt-2 max-w-md text-xs font-semibold text-slate-400">{error}</p>
        </div>
      ) : (
        <div
          ref={scrollRef}
          onScroll={handleScroll}
          className={`max-h-[66vh] space-y-5 overflow-y-auto px-3 py-5 sm:px-6 ${
            isLight ? 'bg-[#B9DCFA]' : 'bg-[#090D16]'
          }`}
        >
          {pageSizes.map((natural, idx) => {
            const pageNum = idx + 1;
            const { width, height } = getDisplaySize(natural);
            return (
              <div
                key={`pdf-page-${moduleId}-${pageNum}`}
                data-page-num={pageNum}
                ref={(el) => {
                  pageBoxRefs.current[idx] = el;
                }}
                className="flex flex-col items-center"
              >
                <div className="mb-1.5 flex w-full max-w-full items-center justify-between px-1 text-[10px] font-extrabold uppercase tracking-wider text-slate-500">
                  <span>
                    Page {pageNum} / {pageCount}
                  </span>
                  <span>{moduleTitle}</span>
                </div>
                <div
                  className="overflow-x-auto rounded-xl border border-[#263640] bg-white shadow-2xl"
                  style={{ minHeight: `${height}px`, minWidth: `${Math.min(width, 300)}px` }}
                >
                  <canvas
                    ref={(el) => {
                      canvasRefs.current[idx] = el;
                    }}
                    className="block"
                  />
                </div>
              </div>
            );
          })}

          {/* End-of-PDF Banner CTA */}
          {pageCount > 0 && onSkipTheory && (
            <div className="mx-auto max-w-xl rounded-2xl border-2 border-[#58CC02]/50 bg-[#131F24] p-5 text-center">
              <CheckCircle2 className="mx-auto h-8 w-8 text-[#58CC02]" />
              <p className="font-silkscreen mt-2 text-sm font-bold text-white">
                Finished Reading {moduleTitle}!
              </p>
              <p className="mt-1 text-xs text-slate-300">
                Ready to test what you just read? Every quiz question and hint comes strictly from
                this PDF.
              </p>
              <button
                type="button"
                onClick={() => {
                  markModuleTheoryExplored(moduleId);
                  onExplored?.(moduleId);
                  onSkipTheory();
                }}
                className="btn-3d mt-4 inline-flex items-center gap-2 rounded-xl border-b-4 border-[#46A302] bg-[#58CC02] px-5 py-2.5 font-silkscreen text-xs font-bold uppercase text-[#0B101E] active:border-b-0"
              >
                Continue to Challenges
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
