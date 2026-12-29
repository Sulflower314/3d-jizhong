import { Component, type ErrorInfo, type ReactNode } from 'react';

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
  stack: string;
}

/** 全局 React 异常兜底：避免未捕获渲染错误导致整页白屏 */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = {
    hasError: false,
    message: '',
    stack: '',
  };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error?.message || String(error),
      stack: error?.stack || '',
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('[ErrorBoundary] 未捕获的界面渲染异常', error, info.componentStack);
  }

  private handleReload = (): void => {
    window.location.reload();
  };

  render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div className="fixed inset-0 z-50 flex flex-col items-center justify-center overflow-hidden bg-[#0b1220] px-6 text-slate-100">
        <div
          className="pointer-events-none absolute inset-0 opacity-90"
          style={{
            background:
              'radial-gradient(120% 80% at 50% 0%, rgba(143,47,34,0.35) 0%, rgba(11,18,32,0) 60%), radial-gradient(90% 70% at 50% 100%, rgba(46,107,80,0.3) 0%, rgba(11,18,32,0) 65%)',
          }}
        />
        <div
          role="alert"
          className="relative z-10 w-full max-w-md rounded-2xl border border-jz-gold/30 bg-slate-950/85 p-6 text-center shadow-glass"
        >
          <p className="font-serif text-lg font-semibold tracking-[0.2em] text-jz-paper">
            校园视图暂时中断
          </p>
          <p className="mt-2 text-xs leading-relaxed text-slate-300">
            界面渲染遇到意外错误，点击下方按钮即可重新进入中山纪念中学 3D 校园。
          </p>
          <button
            type="button"
            onClick={this.handleReload}
            className="mt-5 inline-flex items-center justify-center rounded-full bg-gradient-to-r from-jz-gold to-jz-goldlight px-5 py-2 text-xs font-medium tracking-wider text-jz-ink transition hover:brightness-110 active:scale-95"
          >
            重新加载校园
          </button>

          {this.state.message ? (
            <details className="mt-4 rounded-xl border border-jz-gold/15 bg-slate-900/60 p-3 text-left text-[11px] text-slate-300">
              <summary className="cursor-pointer select-none tracking-wider text-jz-goldlight/85">
                查看错误详情
              </summary>
              <p className="mt-2 break-all font-mono text-red-200/90">{this.state.message}</p>
              {this.state.stack ? (
                <pre className="jz-scroll mt-2 max-h-32 overflow-auto whitespace-pre-wrap break-all font-mono text-[10px] text-slate-400">
                  {this.state.stack}
                </pre>
              ) : null}
            </details>
          ) : null}
        </div>
      </div>
    );
  }
}
