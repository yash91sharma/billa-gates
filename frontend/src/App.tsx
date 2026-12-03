import { Route, Routes } from 'react-router-dom'
import AuthGuard from './components/AuthGuard'
import Layout from './components/Layout'
import { TooltipProvider } from './components/ui/tooltip'
import Dashboard from './pages/Dashboard'
import Destinations from './pages/Destinations'
import JobDetail from './pages/JobDetail'
import Jobs from './pages/Jobs'
import LoginPage from './pages/LoginPage'
import RunDetail from './pages/RunDetail'
import Settings from './pages/Settings'
import SetupPage from './pages/SetupPage'

export default function App() {
  // One tooltip provider for the whole app. `TriggeredByIcon` used to bring
  // its own, which meant a provider per table row — twenty of them on a busy
  // dashboard, each with its own independent hover-delay state.
  return (
    <TooltipProvider delayDuration={200}>
      <Routes>
        <Route path="/setup" element={<SetupPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route element={<AuthGuard />}>
          <Route element={<Layout />}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/jobs" element={<Jobs />} />
            <Route path="/jobs/:id" element={<JobDetail />} />
            <Route path="/destinations" element={<Destinations />} />
            <Route path="/runs/:id" element={<RunDetail />} />
            <Route path="/settings" element={<Settings />} />
          </Route>
        </Route>
      </Routes>
    </TooltipProvider>
  )
}
