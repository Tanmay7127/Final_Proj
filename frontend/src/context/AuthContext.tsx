import React, { createContext, useContext, useState, useEffect } from 'react';
import { User, UserRole } from '../types';
import { api } from '../services/api';

interface AuthContextType {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  isBackendConnected: boolean;
  login: (email: string, password?: string) => Promise<void>;
  register: (data: {
    name: string;
    email: string;
    password?: string;
    phone: string;
    role: UserRole;
    is_equipment_owner?: boolean;
    location: string;
  }) => Promise<void>;
  logout: () => void;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(sessionStorage.getItem('krishi_token'));
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isBackendConnected, setIsBackendConnected] = useState<boolean>(false);

  // Check health and restore auth on mount
  useEffect(() => {
    const initAuth = async () => {
      // Check backend connection status
      const healthy = await api.checkBackendHealth();
      setIsBackendConnected(healthy);

      const savedToken = sessionStorage.getItem('krishi_token');
      try {
        if (savedToken) {
          setUser(await api.getMe());
          setToken(savedToken);
        }
      } catch {
        sessionStorage.removeItem('krishi_token');
        setUser(null);
        setToken(null);
      }
      // Remove obsolete persisted demo sessions and personal data.
      localStorage.removeItem('krishi_token');
      localStorage.removeItem('krishi_user');
      setIsLoading(false);
    };

    initAuth();
  }, []);

  const login = async (email: string, password?: string) => {
    setIsLoading(true);
    try {
      const response = await api.login(email, password);
      setToken(response.access_token);
      setUser(response.user);
      sessionStorage.setItem('krishi_token', response.access_token);

    } finally {
      setIsLoading(false);
    }
  };

  const register = async (data: {
    name: string;
    email: string;
    password?: string;
    phone: string;
    role: UserRole;
    is_equipment_owner?: boolean;
    location: string;
  }) => {
    setIsLoading(true);
    try {
      const response = await api.register(data);
      setToken(response.access_token);
      setUser(response.user);
      sessionStorage.setItem('krishi_token', response.access_token);

    } finally {
      setIsLoading(false);
    }
  };

  const logout = () => {
    sessionStorage.removeItem('krishi_token');
    sessionStorage.removeItem('krishi_user');
    setUser(null);
    setToken(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        isAuthenticated: !!user,
        isLoading,
        isBackendConnected,
        login,
        register,
        logout,
        refreshUser: async () => setUser(await api.getMe()),
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
