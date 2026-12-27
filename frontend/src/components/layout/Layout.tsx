import { useMember } from '../../contexts/app-mode';
import { Navigate, useLocation } from 'react-router-dom';
import { Outlet } from 'react-router-dom';
import { AppModeProvider } from '../../contexts/AppModeContext';
import { Navigation } from './Navigation';

export function Layout() {
  const location = useLocation();
  if (useMember() && location.pathname !== '/') return <Navigate to="/" replace />;
  return (
    <AppModeProvider>
      <div className="dark bg-background-dark text-slate-100 font-display antialiased overflow-hidden h-screen min-h-[100dvh] flex flex-col">
        <Navigation />
        <main className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden">
          <Outlet />
        </main>
      </div>
    </AppModeProvider>
  );
}
