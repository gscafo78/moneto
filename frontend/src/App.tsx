import { useEffect } from 'react'
import { Routes, Route, Navigate } from 'react-router-dom'
import { useAuthStore } from './store/authStore'
import Layout from './components/layout/Layout'
import Login from './pages/Login'
import Register from './pages/Register'
import ForgotPassword from './pages/ForgotPassword'
import ResetPassword from './pages/ResetPassword'
import VerifyEmail from './pages/VerifyEmail'
import Dashboard from './pages/Dashboard'
import Transactions from './pages/Transactions'
import Accounts from './pages/Accounts'
import Categories from './pages/Categories'
import Recurring from './pages/Recurring'
import Report from './pages/Report'
import Settings from './pages/Settings'
import About from './pages/About'

function PrivateRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuthStore()
  if (loading) {
    return (
      <div className="h-dvh flex items-center justify-center">
        <div className="w-8 h-8 border-2 border-brand border-t-transparent rounded-full animate-spin" />
      </div>
    )
  }
  return user ? <>{children}</> : <Navigate to="/login" replace />
}

export default function App() {
  const init = useAuthStore(s => s.init)
  useEffect(() => { init() }, [init])

  return (
    <Routes>
      <Route path="/login"    element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/forgot-password"     element={<ForgotPassword />} />
      <Route path="/reset-password"      element={<ResetPassword />} />
      <Route path="/verify-email"        element={<VerifyEmail />} />
      <Route path="/" element={<PrivateRoute><Layout /></PrivateRoute>}>
        <Route index               element={<Dashboard />} />
        <Route path="transactions" element={<Transactions />} />
        <Route path="accounts"     element={<Accounts />} />
        <Route path="categories"   element={<Categories />} />
        <Route path="recurring"    element={<Recurring />} />
        <Route path="report"       element={<Report />} />
        <Route path="settings"     element={<Settings />} />
        <Route path="about"        element={<About />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
