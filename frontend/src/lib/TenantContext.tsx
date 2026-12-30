"use client";

import React, { createContext, useContext, useEffect, useState, useCallback, useMemo, useRef } from "react";
import { usePathname } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { api, getAuthToken, getStoredUser, setStoredUser, getStoredUserPayload } from "@/lib/api";
import { queryKeys } from "@/lib/queryKeys";
import { queueToast } from "@/lib/ToastContext";

export interface Institute {
  id: string;
  name: string;
  code: string;
}

export interface Branch {
  id: string;
  institute_id: string;
  name: string;
  code: string;
  city: string;
}

interface TenantContextType {
  currentUser: any;
  selectedInstitute: Institute | null;
  selectedBranch: Branch | null;
  institutes: Institute[];
  branches: Branch[];
  allBranches: Branch[];
  loading: boolean;
  isMounted: boolean;
  isRootAdmin: boolean;
  isInstituteDirector: boolean;
  isBranchManager: boolean;
  isLoggingOut: boolean;
  setInstituteId: (id: string) => void;
  setBranchId: (id: string) => void;
  switchTenancy: (
    targetInstituteId?: string | null,
    targetBranchId?: string | null,
    targetInstituteName?: string | null,
    targetBranchName?: string | null
  ) => { instituteName?: string; branchName?: string; switched: boolean };
  refreshTenancy: (seedUser?: any) => Promise<void>;
  logout: () => void;
}

const TenantContext = createContext<TenantContextType | undefined>(undefined);

const STORAGE_INST_KEY = "papergrade_selected_institute_id";
const STORAGE_BRANCH_KEY = "papergrade_selected_branch_id";

export function TenantProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [isMounted, setIsMounted] = useState<boolean>(false);
  const [currentUser, setCurrentUser] = useState<any>(null);
  const [institutes, setInstitutes] = useState<Institute[]>([]);
  const [allBranches, setAllBranches] = useState<Branch[]>([]);
  const [selectedInstitute, setSelectedInstitute] = useState<Institute | null>(null);
  const [selectedBranch, setSelectedBranch] = useState<Branch | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [isLoggingOut, setIsLoggingOut] = useState<boolean>(false);

  const isRootAdmin = currentUser?.role === "ROOT_ADMIN";
  const isInstituteDirector = currentUser?.role === "INSTITUTE_DIRECTOR";
  const isBranchManager = currentUser?.role === "BRANCH_MANAGER";

  const logout = useCallback(() => {
    setIsLoggingOut(true);
    try {
      queryClient.clear();
    } catch {
      // Ignored if queryClient unmounted
    }
    const finalizeLogout = () => {
      api.logout();
      if (typeof window !== "undefined") {
        localStorage.removeItem(STORAGE_INST_KEY);
        localStorage.removeItem(STORAGE_BRANCH_KEY);
        queueToast({
          type: "success",
          title: "Logged Out",
          message: "You have securely signed out of PaperGrade AI.",
        });
        window.location.replace("/auth/login");
      }
    };
    Promise.race([
      api.logoutServer(),
      new Promise<void>((resolve) => setTimeout(resolve, 450)),
    ]).finally(finalizeLogout);
  }, [queryClient]);

  const refreshTenancy = useCallback(async (seedUser?: any) => {
    const token = getAuthToken();
    if (!token) {
      setCurrentUser(null);
      setSelectedBranch(null);
      setSelectedInstitute(null);
      setInstitutes([]);
      setAllBranches([]);
      setLoading(false);
      return;
    }
    // Silently roll valid tokens forward to a fresh 14-day window (non-blocking)
    void api.refreshSessionToken();

    setLoading(true);

    const storedPayload = getStoredUserPayload();
    let rawUser = seedUser || getStoredUser() || storedPayload;
    let me: any = rawUser?.user ? { ...rawUser, ...rawUser.user } : rawUser;

    // Ensure branch_id and institute_id are present from stored JWT payload if missing on me
    if (!me?.branch_id && storedPayload?.branch_id) {
      me = {
        ...me,
        branch_id: storedPayload.branch_id,
        institute_id: storedPayload.institute_id || me?.institute_id,
      };
    }

    if (me) {
      setCurrentUser(me);
    }

    try {
      // Refresh user profile from /api/auth/me when missing fields (e.g. google_picture, student_id_num, branch_id)
      // or when invoked on mount without a pre-hydrated seedUser so all roles stay synced with linked Google avatars.
      if (
        !seedUser ||
        !me?.role ||
        me.google_email === undefined ||
        (me.role === "BRANCH_MANAGER" && !me.branch_id) ||
        (me.role === "STUDENT" && (!me.student_id_num || !me.roll_number))
      ) {
        try {
          const fresh = await api.getMe();
          if (fresh) {
            const nextMe = { ...me, ...fresh };
            const changed = JSON.stringify(nextMe) !== JSON.stringify(me);
            me = nextMe;
            setCurrentUser(me);
            if (changed) {
              setStoredUser(me);
            }
          }
        } catch (e: any) {
          console.warn("TenantContext: api.getMe() fallback failed", e);
          if (e?.status === 401 || /unauthor/i.test(e?.message || "")) {
            setCurrentUser(null);
            setLoading(false);
            return;
          }
        }
      }

      if (!me) {
        setLoading(false);
        return;
      }
      setStoredUser(me);

      // Students and parents do not administer institutes or branches; skip redundant administrative API calls
      if (me.role === "STUDENT" || me.role === "PARENT") {
        setInstitutes([]);
        setAllBranches([]);
        setSelectedBranch(null);
        setSelectedInstitute(null);
        setLoading(false);
        return;
      }

      const [instList, branchList] = await Promise.all([
        api.listInstitutes().catch(() => []),
        api.listBranches().catch(() => []),
      ]);

      setInstitutes(instList);
      setAllBranches(branchList);

      const targetBranchId =
        me.branch_id ||
        me.user?.branch_id ||
        storedPayload?.branch_id ||
        (typeof window !== "undefined" ? localStorage.getItem(STORAGE_BRANCH_KEY) : null);

      const targetInstId =
        me.institute_id ||
        me.user?.institute_id ||
        storedPayload?.institute_id ||
        (typeof window !== "undefined" ? localStorage.getItem(STORAGE_INST_KEY) : null);

      if (me.role === "ROOT_ADMIN") {
        // Restore from storage or fallback to first
        const savedInstId = typeof window !== "undefined" ? localStorage.getItem(STORAGE_INST_KEY) : null;
        const savedBranchId = typeof window !== "undefined" ? localStorage.getItem(STORAGE_BRANCH_KEY) : null;

        const resolvedInst = instList.find((i: Institute) => i.id === savedInstId) || instList[0] || null;
        setSelectedInstitute(resolvedInst);

        const availableBranches = branchList.filter(
          (b: Branch) => !resolvedInst || b.institute_id === resolvedInst.id
        );
        const resolvedBranch = availableBranches.find((b: Branch) => b.id === savedBranchId) || availableBranches[0] || null;
        setSelectedBranch(resolvedBranch);

        if (resolvedInst) localStorage.setItem(STORAGE_INST_KEY, resolvedInst.id);
        if (resolvedBranch) localStorage.setItem(STORAGE_BRANCH_KEY, resolvedBranch.id);
      } else if (me.role === "BRANCH_MANAGER") {
        // For a branch manager, backend /api/branches already returns only their branch!
        // Try finding by targetBranchId, fallback to branchList[0], fallback to constructed branch
        const managerBranch =
          branchList.find((b: Branch) => b.id === targetBranchId) ||
          branchList[0] ||
          (targetBranchId
            ? {
                id: targetBranchId,
                institute_id: targetInstId || "",
                name: "Assigned Branch",
                code: "BRANCH",
                city: "",
              }
            : null);

        const resolvedInstId = managerBranch?.institute_id || targetInstId;
        const managerInst =
          instList.find((i: Institute) => i.id === resolvedInstId) ||
          instList[0] ||
          (resolvedInstId
            ? {
                id: resolvedInstId,
                name: "Assigned Institute",
                code: "INST",
              }
            : null);

        setSelectedInstitute(managerInst);
        setSelectedBranch(managerBranch);

        if (managerInst && localStorage.getItem(STORAGE_INST_KEY) !== managerInst.id) {
          localStorage.setItem(STORAGE_INST_KEY, managerInst.id);
        }
        if (managerBranch && localStorage.getItem(STORAGE_BRANCH_KEY) !== managerBranch.id) {
          localStorage.setItem(STORAGE_BRANCH_KEY, managerBranch.id);
        }
      } else if (me.role === "INSTITUTE_DIRECTOR") {
        const myInstId = me.institute_id || targetInstId;
        const myInst =
          instList.find((i: Institute) => i.id === myInstId) ||
          instList[0] ||
          (myInstId
            ? {
                id: myInstId,
                name: "Assigned Institute",
                code: "INST",
              }
            : null);

        const myBranches = branchList.filter((b: Branch) => !myInst || b.institute_id === myInst.id);

        const savedBranchId = typeof window !== "undefined" ? localStorage.getItem(STORAGE_BRANCH_KEY) : null;
        const directorBranch =
          myBranches.find((b: Branch) => b.id === savedBranchId) ||
          myBranches.find((b: Branch) => b.id === targetBranchId) ||
          myBranches[0] ||
          null;

        setSelectedInstitute(myInst);
        setSelectedBranch(directorBranch);

        if (myInst && localStorage.getItem(STORAGE_INST_KEY) !== myInst.id) {
          localStorage.setItem(STORAGE_INST_KEY, myInst.id);
        }
        if (directorBranch && localStorage.getItem(STORAGE_BRANCH_KEY) !== directorBranch.id) {
          localStorage.setItem(STORAGE_BRANCH_KEY, directorBranch.id);
        }
      }
    } catch {
      // If server is temporarily restarting/unreachable, retain existing session payload
      const stored = getStoredUserPayload();
      if (stored) {
        setCurrentUser(stored);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setIsMounted(true);
    const token = getAuthToken();
    if (token) {
      const stored = getStoredUser() || getStoredUserPayload();
      if (stored) {
        const norm = stored.user ? { ...stored, ...stored.user } : stored;
        setCurrentUser(norm);
        if (norm.role === "BRANCH_MANAGER" || norm.role === "INSTITUTE_DIRECTOR") {
          const savedBranchId = typeof window !== "undefined" ? localStorage.getItem(STORAGE_BRANCH_KEY) : null;
          const branchId = norm.branch_id || savedBranchId;
          if (branchId) {
            setSelectedBranch((prev) => {
              if (prev) return prev;
              return {
                id: branchId,
                institute_id: norm.institute_id || "",
                name: "Branch",
                code: "BRANCH",
                city: "",
              };
            });
          }
        }
      }
    }
    refreshTenancy();
  }, [refreshTenancy]);

  useEffect(() => {
    const relevantKeys = new Set([
      "papergrade_jwt",
      "papergrade_user",
      STORAGE_INST_KEY,
      STORAGE_BRANCH_KEY,
    ]);
    const handleStorageChange = (e: StorageEvent) => {
      if (e.key !== null && !relevantKeys.has(e.key)) {
        return;
      }
      if (e.key !== null && e.oldValue === e.newValue) {
        return;
      }
      refreshTenancy();
    };
    window.addEventListener("storage", handleStorageChange);
    return () => window.removeEventListener("storage", handleStorageChange);
  }, [refreshTenancy]);

  const setInstituteId = useCallback((id: string) => {
    if (!isRootAdmin) return;
    const inst = institutes.find((i) => i.id === id) || null;
    setSelectedInstitute(inst);
    if (inst) {
      localStorage.setItem(STORAGE_INST_KEY, inst.id);
      const branchesForInst = allBranches.filter((b) => b.institute_id === inst.id);
      const nextBranch = branchesForInst[0] || null;
      setSelectedBranch(nextBranch);
      if (nextBranch) {
        localStorage.setItem(STORAGE_BRANCH_KEY, nextBranch.id);
      } else {
        localStorage.removeItem(STORAGE_BRANCH_KEY);
      }
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.batches.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.submissions.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.revaluations.all() });
    }
  }, [isRootAdmin, institutes, allBranches, queryClient]);

  const setBranchId = useCallback((id: string) => {
    if (!isRootAdmin && !isInstituteDirector) return;
    const branch = allBranches.find((b) => b.id === id) || null;
    if (!branch) return;
    if (isInstituteDirector && selectedInstitute && branch.institute_id !== selectedInstitute.id) {
      return; // Prevent switching to branch of another institute
    }
    setSelectedBranch(branch);
    if (branch) {
      localStorage.setItem(STORAGE_BRANCH_KEY, branch.id);
      if (isRootAdmin && (!selectedInstitute || selectedInstitute.id !== branch.institute_id)) {
        const matchingInst = institutes.find((i) => i.id === branch.institute_id) || null;
        setSelectedInstitute(matchingInst);
        if (matchingInst) localStorage.setItem(STORAGE_INST_KEY, matchingInst.id);
      }
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.batches.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.submissions.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.revaluations.all() });
    }
  }, [isRootAdmin, isInstituteDirector, allBranches, selectedInstitute, institutes, queryClient]);

  const switchTenancy = useCallback((
    targetInstituteId?: string | null,
    targetBranchId?: string | null,
    targetInstituteName?: string | null,
    targetBranchName?: string | null
  ): { instituteName?: string; branchName?: string; switched: boolean } => {
    if (!isRootAdmin && !isInstituteDirector) return { switched: false };
    if (!targetBranchId && !targetInstituteId) return { switched: false };
    if (isInstituteDirector && targetInstituteId && selectedInstitute && targetInstituteId !== selectedInstitute.id) {
      return { switched: false };
    }

    // Resolve branch from allBranches, fallback to constructed branch
    const branch = targetBranchId
      ? allBranches.find((b) => b.id === targetBranchId) || {
          id: targetBranchId,
          institute_id: targetInstituteId || "",
          name: targetBranchName || "Branch",
          code: "BRANCH",
          city: "",
        }
      : null;

    const instId = targetInstituteId || branch?.institute_id;
    // Resolve institute from institutes, fallback to constructed institute
    const inst = instId
      ? institutes.find((i) => i.id === instId) || {
          id: instId,
          name: targetInstituteName || "Institute",
          code: "INST",
        }
      : null;

    const isDifferentBranch = Boolean(branch && (!selectedBranch || selectedBranch.id !== branch.id));
    const isDifferentInst = Boolean(inst && (!selectedInstitute || selectedInstitute.id !== inst.id));

    if (isDifferentBranch || isDifferentInst) {
      if (inst) {
        setSelectedInstitute(inst);
        localStorage.setItem(STORAGE_INST_KEY, inst.id);
      }
      if (branch) {
        setSelectedBranch(branch);
        localStorage.setItem(STORAGE_BRANCH_KEY, branch.id);
      }
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.batches.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.submissions.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.revaluations.all() });
      return {
        instituteName: inst?.name || targetInstituteName || undefined,
        branchName: branch?.name || targetBranchName || undefined,
        switched: true,
      };
    }

    return {
      instituteName: selectedInstitute?.name,
      branchName: selectedBranch?.name,
      switched: false,
    };
  }, [isRootAdmin, isInstituteDirector, selectedInstitute, allBranches, institutes, selectedBranch, queryClient]);

  const branches = useMemo(() => {
    if (isBranchManager && selectedBranch) {
      const filtered = allBranches.filter((b) => !selectedInstitute || b.institute_id === selectedInstitute.id);
      if (filtered.length > 0) return filtered;
      return allBranches.length > 0 ? allBranches : [selectedBranch];
    }
    if (isInstituteDirector && selectedInstitute) {
      const filtered = allBranches.filter((b) => b.institute_id === selectedInstitute.id);
      if (filtered.length > 0) return filtered;
      return selectedBranch ? [selectedBranch] : [];
    }
    return selectedInstitute
      ? allBranches.filter((b) => b.institute_id === selectedInstitute.id)
      : allBranches;
  }, [allBranches, selectedInstitute, isBranchManager, isInstituteDirector, selectedBranch]);

  const contextValue = useMemo(
    () => ({
      currentUser,
      selectedInstitute,
      selectedBranch,
      institutes,
      branches,
      allBranches,
      loading,
      isMounted,
      isRootAdmin,
      isInstituteDirector,
      isBranchManager,
      isLoggingOut,
      setInstituteId,
      setBranchId,
      switchTenancy,
      refreshTenancy,
      logout,
    }),
    [
      currentUser,
      selectedInstitute,
      selectedBranch,
      institutes,
      branches,
      allBranches,
      loading,
      isMounted,
      isRootAdmin,
      isInstituteDirector,
      isBranchManager,
      isLoggingOut,
      setInstituteId,
      setBranchId,
      switchTenancy,
      refreshTenancy,
      logout,
    ]
  );

  return (
    <TenantContext.Provider value={contextValue}>
      {children}
    </TenantContext.Provider>
  );
}

export function useTenant() {
  const context = useContext(TenantContext);
  if (!context) {
    throw new Error("useTenant must be used within a TenantProvider");
  }
  return context;
}
