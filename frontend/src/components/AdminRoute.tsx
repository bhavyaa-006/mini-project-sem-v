import React from 'react';
import { Navigate } from 'react-router-dom';
import { RefreshCw } from 'lucide-react';
import { useAuth } from '../context/useAuth';

interface AdminRouteProps {
  children: React.ReactElement;
}

/**
 * Route guard for /admin.
 * Blocks unauthenticated and non-admin users until backend verification confirms admin role.
 */
export const AdminRoute: React.FC<AdminRouteProps> = ({ children }) => {
  const { user, isLoggedIn, isAdmin, isAuthLoading } = useAuth();

  if (isAuthLoading) {
    return (
      <div className="min-h-[60vh] flex flex-col items-center justify-center gap-3 text-neutral-500">
        <RefreshCw className="w-6 h-6 animate-spin text-[#27AE60]" />
        <span className="text-xs font-semibold">Verifying admin permissions…</span>
      </div>
    );
  }

  if (!isLoggedIn || !user) {
    return <Navigate to="/login" replace />;
  }

  if (!isAdmin || (user.is_admin !== true && user.role !== 'admin')) {
    return <Navigate to="/" replace />;
  }

  return children;
};

export default AdminRoute;
