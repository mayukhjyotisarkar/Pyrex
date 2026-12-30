import { MotionConfig } from 'framer-motion';
import { Suspense, lazy } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AnimatedPixelBackdrop } from './components/AnimatedPixelBackdrop';
import { LandingNavbar } from './components/LandingNavbar';
import { PixelHourglassLoader } from './components/LottieWidgets';
import { Navbar } from './components/Navbar';
import { PostLoginWelcome } from './components/PostLoginWelcome';
import { RiveMascot } from './components/RiveMascot';
import { SnakeCursor } from './components/SnakeCursor';
import { AuthProvider } from './context/AuthContext';
import { MascotProvider } from './context/MascotContext';
import { ThemeProvider } from './context/ThemeContext';
import { useAuth } from './context/useAuth';
import { useMascot } from './context/useMascot';
import { LandingPage } from './pages/LandingPage';

// Lazy-load secondary pages so PDF.js & CodeMirror 6 don't bloat the initial landing bundle
const AssessmentPage = lazy(() =>
  import('./pages/AssessmentPage').then((m) => ({ default: m.AssessmentPage }))
);
const AuthPage = lazy(() =>
  import('./pages/AuthPage').then((m) => ({ default: m.AuthPage }))
);
const CharacterSelectPage = lazy(() =>
  import('./pages/CharacterSelectPage').then((m) => ({ default: m.CharacterSelectPage }))
);
const CommunityPage = lazy(() =>
  import('./pages/CommunityPage').then((m) => ({ default: m.CommunityPage }))
);
const CurriculumPage = lazy(() =>
  import('./pages/CurriculumPage').then((m) => ({ default: m.CurriculumPage }))
);
const EventsPage = lazy(() =>
  import('./pages/EventsPage').then((m) => ({ default: m.EventsPage }))
);
const EvolutionPage = lazy(() =>
  import('./pages/EvolutionPage').then((m) => ({ default: m.EvolutionPage }))
);
const LeaderboardPage = lazy(() =>
  import('./pages/LeaderboardPage').then((m) => ({ default: m.LeaderboardPage }))
);
const LessonPage = lazy(() =>
  import('./pages/LessonPage').then((m) => ({ default: m.LessonPage }))
);
const PracticePage = lazy(() =>
  import('./pages/PracticePage').then((m) => ({ default: m.PracticePage }))
);

function RouteLoadingFallback() {
  return (
    <div className="bg-pixel-grid flex min-h-[70vh] items-center justify-center bg-[#0B101E]">
      <PixelHourglassLoader size={52} label="Loading Realm..." />
    </div>
  );
}

function AppShell() {
  const location = useLocation();
  const {
    showPostLoginWelcome,
    welcomeVariant,
    welcomeCourseTitle,
    dismissPostLoginWelcome,
    user,
  } = useAuth();
  const { isLessonActive } = useMascot();
  const hideNavbar =
    location.pathname === '/' ||
    location.pathname === '/login' ||
    location.pathname.startsWith('/lesson/');
  const showCornerMascot = !hideNavbar && !showPostLoginWelcome && !isLessonActive;

  return (
    <div className="relative min-h-screen">
      <AnimatedPixelBackdrop />
      <SnakeCursor />
      <div className="relative z-10">
        {location.pathname === '/' ? <LandingNavbar /> : !hideNavbar && <Navbar />}
        <Suspense fallback={<RouteLoadingFallback />}>
          <Routes>
            <Route path="/" element={<LandingPage />} />
            <Route path="/dashboard" element={<CurriculumPage />} />
            <Route path="/learn" element={<CurriculumPage />} />
            <Route path="/character-select" element={<CharacterSelectPage />} />
            <Route path="/assessment" element={<AssessmentPage />} />
            <Route path="/evolution" element={<EvolutionPage />} />
            <Route path="/shop" element={<EvolutionPage />} />
            <Route path="/leaderboard" element={<LeaderboardPage />} />
            <Route path="/events" element={<EventsPage />} />
            <Route path="/practice" element={<PracticePage />} />
            <Route path="/community" element={<CommunityPage />} />
            <Route path="/blog" element={<CommunityPage />} />
            <Route path="/lesson/:moduleId/:lessonId" element={<LessonPage />} />
            <Route path="/login" element={<AuthPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </div>

      {showCornerMascot && (
        <div className="fixed right-4 bottom-4 z-30 hidden sm:block">
          <RiveMascot size={74} showSpeechStatus />
        </div>
      )}

      <PostLoginWelcome
        visible={showPostLoginWelcome}
        username={user?.username}
        variant={welcomeVariant}
        courseTitle={welcomeCourseTitle}
        onComplete={dismissPostLoginWelcome}
      />
    </div>
  );
}

export function App() {
  return (
    <MotionConfig reducedMotion="user">
      <ThemeProvider>
        <AuthProvider>
          <MascotProvider>
            <BrowserRouter>
              <AppShell />
            </BrowserRouter>
          </MascotProvider>
        </AuthProvider>
      </ThemeProvider>
    </MotionConfig>
  );
}

export default App;
