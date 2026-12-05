import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { Navbar } from './components/Navbar';
import { Footer } from './components/Footer';
import { AdminRoute } from './components/AdminRoute';
import { ProductAnalysisView } from './views/ProductAnalysisView';
import { HistoryView } from './views/HistoryView';
import { ProfileView } from './views/ProfileView';
import { AdminView } from './views/AdminView';
import { LoginView } from './views/LoginView';

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <BrowserRouter>
        <div className="min-h-screen flex flex-col bg-white text-neutral-900 font-sans selection:bg-[#27AE60]/20 selection:text-[#1E8449]">
          {/* Yuka-Inspired Responsive App Shell Navigation */}
          <Navbar />

          {/* Dynamic Route Content */}
          <div className="flex-1">
            <Routes>
              <Route path="/" element={<ProductAnalysisView />} />
              <Route path="/history" element={<HistoryView />} />
              <Route path="/profile" element={<ProfileView />} />
              <Route
                path="/admin"
                element={
                  <AdminRoute>
                    <AdminView />
                  </AdminRoute>
                }
              />
              <Route path="/login" element={<LoginView />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </div>

          {/* Informational Guidance & Legal Metrology Disclaimer Footer */}
          <Footer />
        </div>
      </BrowserRouter>
    </AuthProvider>
  );
};

export default App;
