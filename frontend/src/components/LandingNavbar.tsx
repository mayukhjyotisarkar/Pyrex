import { Moon, Sun } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTheme } from '../context/useTheme';

export function LandingNavbar() {
  const { isLight, toggleTheme } = useTheme();

  return (
    <header className="sticky top-0 z-40 border-b-2 border-[#1E293B] bg-[#0B101E]/95 backdrop-blur-md">
      <nav aria-label="Front page navigation" className="mx-auto flex h-16 max-w-6xl items-center justify-end gap-2 px-4 sm:gap-3 sm:px-6">
        <Link to="/events" className="rounded-xl px-3 py-2 text-xs font-extrabold uppercase tracking-wider text-slate-300 transition-colors hover:bg-[#1E293B]/70 hover:text-white sm:text-sm">
          Events
        </Link>
        <Link to="/community" className="rounded-xl px-3 py-2 text-xs font-extrabold uppercase tracking-wider text-slate-300 transition-colors hover:bg-[#1E293B]/70 hover:text-white sm:text-sm">
          Community
        </Link>
        <button
          type="button"
          onClick={toggleTheme}
          title={isLight ? 'Switch to Dark Mode' : 'Switch to Light Mode'}
          aria-label={isLight ? 'Switch to Dark Mode' : 'Switch to Light Mode'}
          className="btn-3d rounded-xl border-2 border-[#37464F] border-b-4 bg-[#131F24] p-2 text-slate-300 hover:text-white active:border-b-2"
        >
          {isLight ? <Moon className="h-4 w-4 text-[#1CB0F6]" /> : <Sun className="h-4 w-4 text-[#FF9600]" />}
        </button>
        <Link to="/login" className="btn-3d inline-flex items-center justify-center rounded-2xl border-b-4 border-[#CC7700] bg-[#FF9600] px-4 py-2 text-xs font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 active:border-b-0 sm:text-sm">
          Login
        </Link>
      </nav>
    </header>
  );
}
