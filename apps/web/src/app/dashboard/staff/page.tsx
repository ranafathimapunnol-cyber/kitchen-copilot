
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import {
  Activity,
  ChefHat,
  ChevronDown,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  UserPlus,
  Users,
  X,
} from "lucide-react";

import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import IconButton from "@/components/ui/IconButton";
import Input from "@/components/ui/Input";
import Modal from "@/components/ui/Modal";
import Pagination from "@/components/ui/Pagination";
import PageHeader from "@/components/ui/PageHeader";
import { EmptyState, Skeleton, Spinner } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { cn } from "@/components/ui/cn";
import { api } from "@/lib/api/client";
import { ENDPOINTS } from "@/lib/api/endpoints";

type UserRole = "STAFF" | "KITCHEN_MANAGER";

type StaffMember = {
  id: number;
  full_name: string;
  email: string;
  is_active: boolean;
  role?: string;
};

type Permission = {
  id: number;
  action: "CREATE" | "READ" | "UPDATE" | "ACKNOWLEDGE" | "RESOLVE" | "DELETE";
  permission_code: string;
  assignable: boolean;
};

type PermissionModule = {
  id: number;
  name: string;
  code: string;
  permissions: Permission[];
};

type AssignedPermission = {
  id: number;
  permission_code: string;
  action: string;
  module_id: number;
  module_name: string;
  module_code: string;
  assignable: boolean;
  effective?: boolean;
};

type StaffDetail = {
  staff: StaffMember;
  permissions: AssignedPermission[];
};

const ACTION_LABELS: Record<string, string> = {
  READ: "View",
  CREATE: "Create",
  UPDATE: "Edit",
  ACKNOWLEDGE: "Acknowledge",
  RESOLVE: "Resolve",
  DELETE: "Delete",
};

/** Clearer labels where the action name alone would mislead. */
const CODE_LABELS: Record<string, string> = {
  "alert.read": "View alerts",
  "alert.acknowledge": "Acknowledge alerts",
  "alert.resolve": "Resolve alerts",
  "alert_rule.read": "View alert rules",
  "notification.read": "View notifications",
  "notification.update": "Mark notifications as read",
};

function permissionLabel(permission: { action: string; permission_code: string }) {
  return CODE_LABELS[permission.permission_code] ?? ACTION_LABELS[permission.action] ?? permission.action;
}

const ROLE_LABELS: Record<string, string> = {
  STAFF: "Staff",
  KITCHEN_MANAGER: "Kitchen Manager",
  ADMIN: "Admin",
};

function getErrorMessage(error: unknown) {
  return error instanceof Error
    ? error.message
    : "Something went wrong. Please try again.";
}

function initials(name: string) {
  const parts = name.trim().split(/\s+/).filter(Boolean);

  if (!parts.length) return "?";
  if (parts.length === 1) return parts[0].charAt(0).toUpperCase();

  return (
    parts[0].charAt(0) +
    parts[parts.length - 1].charAt(0)
  ).toUpperCase();
}

function getRole(member: StaffMember): string {
  return member.role?.toUpperCase() || "STAFF";
}

function getRoleLabel(role: string) {
  return ROLE_LABELS[role] || role.replaceAll("_", " ");
}

function sameIds(a: number[], b: number[]) {
  if (a.length !== b.length) return false;

  const set = new Set(a);
  return b.every((id) => set.has(id));
}

export default function StaffManagementPage() {
  const toast = useToast();

  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [modules, setModules] = useState<PermissionModule[]>([]);

  const [selectedStaffId, setSelectedStaffId] =
    useState<number | null>(null);

  const [selectedPermissionIds, setSelectedPermissionIds] =
    useState<number[]>([]);

  const [savedPermissionIds, setSavedPermissionIds] =
    useState<number[]>([]);

  const [keptPermissions, setKeptPermissions] =
    useState<AssignedPermission[]>([]);

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [creating, setCreating] = useState(false);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [pendingSwitch, setPendingSwitch] =
    useState<StaffMember | null>(null);

  const [query, setQuery] = useState("");
  const [roleFilter, setRoleFilter] = useState("ALL");
  const [statusFilter, setStatusFilter] = useState("ALL");

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [createRole, setCreateRole] = useState<UserRole>("STAFF");

  const [error, setError] = useState("");
  const [createError, setCreateError] = useState("");

  const selectedStaff = useMemo(
    () =>
      staff.find((member) => member.id === selectedStaffId) ?? null,
    [staff, selectedStaffId]
  );

  const assignableModules = useMemo(
    () =>
      modules
        .map((module) => ({
          ...module,
          permissions: module.permissions.filter(
            (permission) => permission.assignable
          ),
        }))
        .filter((module) => module.permissions.length > 0),
    [modules]
  );

  const assignableCount = assignableModules.reduce(
    (total, module) => total + module.permissions.length,
    0
  );

  const dirty =
    selectedStaff !== null &&
    !sameIds(selectedPermissionIds, savedPermissionIds);

  const activeCount = staff.filter(
    (member) => member.is_active
  ).length;

  const inactiveCount = staff.length - activeCount;

  const managerCount = staff.filter(
    (member) => getRole(member) === "KITCHEN_MANAGER"
  ).length;

  const staffCount = staff.filter(
    (member) => getRole(member) === "STAFF"
  ).length;

  const visibleStaff = useMemo(() => {
    const needle = query.trim().toLowerCase();

    return staff.filter((member) => {
      const matchesQuery =
        !needle ||
        `${member.full_name} ${member.email}`
          .toLowerCase()
          .includes(needle);

      const matchesRole =
        roleFilter === "ALL" ||
        getRole(member) === roleFilter;

      const matchesStatus =
        statusFilter === "ALL" ||
        (statusFilter === "ACTIVE" && member.is_active) ||
        (statusFilter === "INACTIVE" && !member.is_active);

      return matchesQuery && matchesRole && matchesStatus;
    });
  }, [staff, query, roleFilter, statusFilter]);

  // Team list pagination; back to page 1 whenever search or filters change.
  const filterKey = `${query}|${roleFilter}|${statusFilter}`;
  const [pageState, setPageState] = useState({ key: "", page: 1 });
  const [pageSize, setPageSize] = useState(10);
  const pageCount = Math.max(1, Math.ceil(visibleStaff.length / pageSize));
  const currentPage = Math.min(pageState.key === filterKey ? pageState.page : 1, pageCount);
  const pagedStaff = visibleStaff.slice((currentPage - 1) * pageSize, currentPage * pageSize);

  const applyStaffDetail = (detail: StaffDetail) => {
    const assigned = detail.permissions
      .filter((permission) => permission.assignable)
      .map((permission) => permission.id);

    setSelectedPermissionIds(assigned);
    setSavedPermissionIds(assigned);

    setKeptPermissions(
      detail.permissions.filter(
        (permission) => !permission.assignable
      )
    );
  };

  const fetchData = useCallback(() => {
    return Promise.all([
      api.get<StaffMember[]>(ENDPOINTS.staff),
      api.get<PermissionModule[]>(ENDPOINTS.authorizationModules),
    ])
      .then(([staffResult, modulesResult]) => {
        setStaff(staffResult);
        setModules(modulesResult);
        setError("");
      })
      .catch((err: unknown) => {
        setError(getErrorMessage(err));
      })
      .finally(() => {
        setLoading(false);
        setRefreshing(false);
      });
  }, []);

  useEffect(() => {
    void fetchData();
  }, [fetchData]);

  const loadData = () => {
    setRefreshing(true);
    return fetchData();
  };

  const selectStaff = async (member: StaffMember) => {
    setSelectedStaffId(member.id);
    setDetailLoading(true);
    setError("");

    try {
      const detail = await api.get<StaffDetail>(
        `${ENDPOINTS.staff}/${member.id}`
      );

      applyStaffDetail(detail);
    } catch (err) {
      setSelectedPermissionIds([]);
      setSavedPermissionIds([]);
      setKeptPermissions([]);
      setError(getErrorMessage(err));
    } finally {
      setDetailLoading(false);
    }
  };

  const requestSelect = (member: StaffMember) => {
    if (member.id === selectedStaffId) return;

    if (dirty) {
      setPendingSwitch(member);
      return;
    }

    void selectStaff(member);
  };

  const togglePermission = (permissionId: number) => {
    setSelectedPermissionIds((current) =>
      current.includes(permissionId)
        ? current.filter((id) => id !== permissionId)
        : [...current, permissionId]
    );
  };

  const toggleModule = (module: PermissionModule) => {
    const ids = module.permissions.map(
      (permission) => permission.id
    );

    setSelectedPermissionIds((current) => {
      const allOn = ids.every((id) => current.includes(id));

      return allOn
        ? current.filter((id) => !ids.includes(id))
        : [...new Set([...current, ...ids])];
    });
  };

  const openCreateForm = () => {
    setFullName("");
    setEmail("");
    setPassword("");
    setCreateRole("STAFF");
    setCreateError("");
    setShowCreateForm(true);
  };

  const createStaff = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();

    setCreating(true);
    setCreateError("");

    try {
      const created = await api.post<StaffMember>(
        ENDPOINTS.createUser,
        {
          full_name: fullName.trim(),
          email: email.trim(),
          password,
          role: createRole,
        }
      );

      setFullName("");
      setEmail("");
      setPassword("");
      setShowCreateForm(false);

      const updatedStaff = await api.get<StaffMember[]>(
        ENDPOINTS.staff
      );

      setStaff(updatedStaff);

      if (createRole === "KITCHEN_MANAGER") {
        toast.success(
          `${created.full_name || "Kitchen Manager"} created successfully.`
        );
      } else {
        toast.success(
          `${created.full_name || "Staff account"} created successfully.`
        );

        const newMember =
          updatedStaff.find((member) => member.id === created.id) ||
          created;

        await selectStaff(newMember);
      }
    } catch (err) {
      setCreateError(getErrorMessage(err));
    } finally {
      setCreating(false);
    }
  };

  const savePermissions = async () => {
    if (selectedStaffId === null) return;

    setSaving(true);
    setError("");

    const assignableIds = new Set(
      assignableModules.flatMap((module) =>
        module.permissions.map((permission) => permission.id)
      )
    );

    try {
      await api.put(
        `${ENDPOINTS.staff}/${selectedStaffId}/permissions`,
        {
          permission_ids: selectedPermissionIds.filter((id) =>
            assignableIds.has(id)
          ),
        }
      );

      const detail = await api.get<StaffDetail>(
        `${ENDPOINTS.staff}/${selectedStaffId}`
      );

      applyStaffDetail(detail);
      toast.success("Staff permissions saved.");
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const selectAllPermissions = () => {
    setSelectedPermissionIds(
      assignableModules.flatMap((module) =>
        module.permissions.map((permission) => permission.id)
      )
    );
  };

  const clearFilters = () => {
    setQuery("");
    setRoleFilter("ALL");
    setStatusFilter("ALL");
  };

  return (
    <div className="space-y-6 pb-10">
      <PageHeader
        eyebrow="Administration"
        icon={Users}
        title="User Management"
        description="Manage your campus team, user roles and access permissions."
        actions={
          <Button
            onClick={openCreateForm}
            icon={<UserPlus size={17} aria-hidden />}
          >
            Add User
          </Button>
        }
      />

      {error && (
        <Alert tone="error" onDismiss={() => setError("")}>
          {error}
        </Alert>
      )}

      {/* Summary cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[
          {
            label: "Total Users",
            value: staff.length,
            detail: "All campus accounts",
            icon: Users,
            iconClass: "text-brand-700",
            iconBg: "bg-brand-50",
          },
          {
            label: "Active Users",
            value: activeCount,
            detail: inactiveCount
              ? `${inactiveCount} inactive`
              : "Accounts enabled",
            icon: Activity,
            iconClass: "text-emerald-700",
            iconBg: "bg-emerald-50",
          },
          {
            label: "Staff Members",
            value: staffCount,
            detail: "Permission-based access",
            icon: ShieldCheck,
            iconClass: "text-blue-700",
            iconBg: "bg-blue-50",
          },
          {
            label: "Kitchen Managers",
            value: managerCount,
            detail: "Operational access",
            icon: ChefHat,
            iconClass: "text-amber-700",
            iconBg: "bg-amber-50",
          },
        ].map((item) => {
          const ItemIcon = item.icon;

          return (
            <Card key={item.label} className="p-5">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-sm font-medium text-slate-500">
                    {item.label}
                  </p>
                  <p className="mt-2 text-3xl font-bold tracking-tight text-slate-900">
                    {loading ? "—" : item.value}
                  </p>
                  <p className="mt-1 text-xs text-slate-400">
                    {item.detail}
                  </p>
                </div>

                <div className={cn("rounded-xl p-3", item.iconBg)}>
                  <ItemIcon
                    size={22}
                    className={item.iconClass}
                    aria-hidden
                  />
                </div>
              </div>
            </Card>
          );
        })}
      </div>

      {/* Main directory */}
      <Card className="overflow-hidden">
        <CardHeader
          title="Team Members"
          subtitle={
            loading
              ? "Loading user accounts..."
              : `${visibleStaff.length} of ${staff.length} accounts`
          }
          icon={Users}
          iconTone="brand"
          action={
            <IconButton
              size="sm"
              icon={
                <RefreshCw
                  size={16}
                  className={refreshing ? "animate-spin" : undefined}
                />
              }
              label="Refresh users"
              disabled={loading || refreshing}
              onClick={() => void loadData()}
            />
          }
        />

        {/* Search and filters */}
        <div className="space-y-3 border-t border-slate-100 bg-slate-50/60 p-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
            <div className="relative min-w-0 flex-1">
              <Search
                size={17}
                className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"
              />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search by name or email..."
                aria-label="Search users"
                className="h-11 w-full rounded-xl border border-slate-200 bg-white pl-10 pr-4 text-sm text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10"
              />
            </div>

            <div className="flex flex-wrap gap-2">
              <div className="relative">
                <select
                  value={roleFilter}
                  onChange={(event) => setRoleFilter(event.target.value)}
                  aria-label="Filter by role"
                  className="h-11 appearance-none rounded-xl border border-slate-200 bg-white py-2 pl-3 pr-9 text-sm font-medium text-slate-700 outline-none focus:border-brand-500"
                >
                  <option value="ALL">All roles</option>
                  <option value="STAFF">Staff</option>
                  <option value="KITCHEN_MANAGER">Kitchen Manager</option>
                </select>
                <ChevronDown
                  size={15}
                  className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-slate-400"
                />
              </div>

              <div className="relative">
                <select
                  value={statusFilter}
                  onChange={(event) => setStatusFilter(event.target.value)}
                  aria-label="Filter by status"
                  className="h-11 appearance-none rounded-xl border border-slate-200 bg-white py-2 pl-3 pr-9 text-sm font-medium text-slate-700 outline-none focus:border-brand-500"
                >
                  <option value="ALL">All statuses</option>
                  <option value="ACTIVE">Active</option>
                  <option value="INACTIVE">Inactive</option>
                </select>
                <ChevronDown
                  size={15}
                  className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-slate-400"
                />
              </div>

              {(query || roleFilter !== "ALL" || statusFilter !== "ALL") && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={clearFilters}
                  icon={<X size={15} />}
                >
                  Clear
                </Button>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
            <SlidersHorizontal size={14} />
            <span>Quick filters:</span>
            <button
              type="button"
              onClick={() => {
                setRoleFilter("ALL");
                setStatusFilter("ACTIVE");
              }}
              className="rounded-full border border-slate-200 bg-white px-3 py-1.5 font-medium transition hover:border-brand-300 hover:text-brand-700"
            >
              Active users
            </button>
            <button
              type="button"
              onClick={() => {
                setRoleFilter("STAFF");
                setStatusFilter("ALL");
              }}
              className="rounded-full border border-slate-200 bg-white px-3 py-1.5 font-medium transition hover:border-brand-300 hover:text-brand-700"
            >
              Staff
            </button>
            <button
              type="button"
              onClick={() => {
                setRoleFilter("KITCHEN_MANAGER");
                setStatusFilter("ALL");
              }}
              className="rounded-full border border-slate-200 bg-white px-3 py-1.5 font-medium transition hover:border-brand-300 hover:text-brand-700"
            >
              Kitchen Managers
            </button>
          </div>
        </div>

        {/* User list */}
        {loading ? (
          <div className="space-y-3 p-5" role="status">
            {Array.from({ length: 5 }, (_, index) => (
              <Skeleton key={index} className="h-16 w-full" />
            ))}
          </div>
        ) : staff.length === 0 ? (
          <EmptyState
            icon={Users}
            title="No users yet"
            description="Create your first user account to get started."
            action={
              <Button
                onClick={openCreateForm}
                icon={<UserPlus size={16} />}
              >
                Add User
              </Button>
            }
          />
        ) : visibleStaff.length === 0 ? (
          <EmptyState
            icon={Search}
            title="No matching users"
            description="Try changing your search or filters."
          />
        ) : (
          <div className="divide-y divide-slate-100">
            {pagedStaff.map((member) => {
              const selected = selectedStaffId === member.id;
              const role = getRole(member);
              const isManager = role === "KITCHEN_MANAGER";

              return (
                <div
                  key={member.id}
                  className={cn(
                    "flex flex-col gap-4 px-5 py-4 transition sm:flex-row sm:items-center sm:justify-between",
                    selected
                      ? "bg-brand-50/60"
                      : "bg-white hover:bg-slate-50/70"
                  )}
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <div
                      className={cn(
                        "flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl text-sm font-bold",
                        isManager
                          ? "bg-amber-100 text-amber-800"
                          : "bg-brand-100 text-brand-800"
                      )}
                    >
                      {initials(member.full_name)}
                    </div>

                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="truncate font-semibold text-slate-900">
                          {member.full_name}
                        </p>
                        <Badge
                          tone={isManager ? "warning" : "neutral"}
                        >
                          {getRoleLabel(role)}
                        </Badge>
                      </div>
                      <p className="mt-1 truncate text-sm text-slate-500">
                        {member.email}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center justify-between gap-3 sm:justify-end">
                    <Badge
                      tone={member.is_active ? "success" : "neutral"}
                      dot
                    >
                      {member.is_active ? "Active" : "Inactive"}
                    </Badge>

                    <Button
                      size="sm"
                      variant={selected ? "secondary" : "ghost"}
                      onClick={() => requestSelect(member)}
                    >
                      {selected ? "Selected" : "Manage access"}
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
        {!loading && visibleStaff.length > 0 && (
          <Pagination
            page={currentPage}
            pageCount={pageCount}
            total={visibleStaff.length}
            pageSize={pageSize}
            noun="accounts"
            pageSizeOptions={[10, 25, 50]}
            onPageChange={(next) => setPageState({ key: filterKey, page: next })}
            onPageSizeChange={(size) => {
              setPageSize(size);
              setPageState({ key: filterKey, page: 1 });
            }}
          />
        )}
      </Card>

      {/* Kitchen Manager information */}
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <div className="rounded-xl bg-amber-50 p-3">
              <ChefHat size={22} className="text-amber-700" />
            </div>
            <div>
              <h2 className="font-semibold text-slate-900">
                Kitchen Manager Role
              </h2>
              <p className="mt-1 max-w-3xl text-sm leading-6 text-slate-500">
                Kitchen Managers have operational access to kitchen
                activities, inventory, purchasing and supplier payments.
                They cannot create users, manage permissions or delete
                stock-added items.
              </p>
            </div>
          </div>
          <Badge tone="success">Operational access</Badge>
        </div>

        <div className="grid gap-3 border-t border-slate-100 bg-slate-50/60 p-5 sm:grid-cols-2">
          <div className="rounded-xl border border-emerald-100 bg-white p-4">
            <p className="text-sm font-semibold text-emerald-700">
              Allowed
            </p>
            <p className="mt-2 text-sm leading-6 text-slate-600">
              Dashboard, headcount, inventory, stock additions and edits,
              purchase orders, suppliers, supplier payments, goods
              receipts, consumption, outsourced food, menus, tasks and
              audit logs.
            </p>
          </div>

          <div className="rounded-xl border border-red-100 bg-white p-4">
            <p className="text-sm font-semibold text-red-700">
              Restricted
            </p>
            <p className="mt-2 text-sm leading-6 text-slate-600">
              Creating Staff or Kitchen Manager accounts, changing Staff
              permissions and deleting stock-added items.
            </p>
          </div>
        </div>
      </Card>

      {/* Permission editor */}
      <Card className="overflow-hidden">
        <CardHeader
          title={
            selectedStaff
              ? `Access Control`
              : "Permission Management"
          }
          subtitle={
            selectedStaff
              ? `Configure permissions for ${selectedStaff.full_name}`
              : "Select a Staff account to configure its module access."
          }
          icon={ShieldCheck}
          iconTone="brand"
          action={
            selectedStaff && !detailLoading ? (
              <Badge tone={dirty ? "warning" : "success"} dot>
                {dirty ? "Unsaved changes" : "Saved"}
              </Badge>
            ) : undefined
          }
        />

        {!selectedStaff ? (
          <div className="px-5 py-10">
            <EmptyState
              icon={ShieldCheck}
              title="Select a Staff member"
              description="Choose a Staff account from the directory above to manage its access."
            />
          </div>
        ) : getRole(selectedStaff) !== "STAFF" ? (
          <div className="p-5">
            <Alert tone="info">
              Kitchen Managers receive operational access through their
              role. Staff permission assignment is not available for this
              account.
            </Alert>
          </div>
        ) : !selectedStaff.is_active ? (
          <div className="p-5" data-inactive-notice>
            <Alert tone="info">
              This account is inactive. Reactivate it on User Accounts before
              changing its permissions; its earlier permissions are kept.
            </Alert>
          </div>
        ) : detailLoading ? (
          <Spinner label="Loading permissions..." className="py-16" />
        ) : (
          <>
            <div className="flex flex-col gap-3 border-b border-slate-100 bg-slate-50/60 p-5 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-100 text-sm font-bold text-brand-800">
                  {initials(selectedStaff.full_name)}
                </div>
                <div>
                  <p className="font-semibold text-slate-900">
                    {selectedStaff.full_name}
                  </p>
                  <p className="text-xs text-slate-500">
                    {selectedPermissionIds.length} of {assignableCount}{" "}
                    permissions enabled
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={selectAllPermissions}
                >
                  Select all
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setSelectedPermissionIds([])}
                >
                  Clear all
                </Button>
              </div>
            </div>

            <div className="space-y-4 p-5">
              {keptPermissions.length > 0 && (
                <Alert
                  tone="warning"
                  title="Older permissions retained"
                >
                  <p>
                    These permissions are no longer assignable. Saving
                    will leave them unchanged.
                  </p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {keptPermissions.map((permission) => (
                      <Badge
                        key={permission.id}
                        tone={
                          permission.effective === false
                            ? "neutral"
                            : "warning"
                        }
                      >
                        {permission.module_name} · {permission.action}
                      </Badge>
                    ))}
                  </div>
                </Alert>
              )}

              {assignableModules.length === 0 ? (
                <EmptyState
                  icon={ShieldCheck}
                  title="No assignable permissions"
                  description="There are currently no permissions available to assign."
                />
              ) : (
                <div className="grid gap-4 xl:grid-cols-2">
                  {assignableModules.map((module) => {
                    const ids = module.permissions.map(
                      (permission) => permission.id
                    );

                    const onCount = ids.filter((id) =>
                      selectedPermissionIds.includes(id)
                    ).length;

                    const allOn = onCount === ids.length;

                    return (
                      <div
                        key={module.id}
                        className="overflow-hidden rounded-2xl border border-slate-200 bg-white"
                      >
                        <div className="flex items-center justify-between gap-3 border-b border-slate-100 bg-slate-50/70 px-4 py-3">
                          <div>
                            <h3 className="font-semibold text-slate-900">
                              {module.name}
                            </h3>
                            <p className="mt-0.5 text-xs text-slate-500">
                              {onCount} of {ids.length} permissions enabled
                            </p>
                          </div>

                          <button
                            type="button"
                            onClick={() => toggleModule(module)}
                            className={cn(
                              "rounded-lg border px-3 py-1.5 text-xs font-semibold transition",
                              allOn
                                ? "border-brand-200 bg-brand-50 text-brand-700"
                                : "border-slate-200 bg-white text-slate-600 hover:border-brand-300"
                            )}
                          >
                            {allOn ? "Clear all" : "Enable all"}
                          </button>
                        </div>

                        <div className="divide-y divide-slate-100">
                          {module.permissions.map((permission) => {
                            const checked =
                              selectedPermissionIds.includes(permission.id);


                            return (
                              <label
                                key={permission.id}
                                className="flex cursor-pointer items-center justify-between gap-3 px-4 py-3 transition hover:bg-slate-50"
                              >
                                <div>
                                  <p className="text-sm font-medium text-slate-800">
                                    {permissionLabel(permission)}
                                  </p>
                                  <p className="mt-0.5 text-xs text-slate-400">
                                    {permission.permission_code}
                                  </p>
                                </div>

                                <span
                                  className={cn(
                                    "flex h-6 w-11 shrink-0 items-center rounded-full p-1 transition",
                                    checked
                                      ? "bg-brand-600"
                                      : "bg-slate-200"
                                  )}
                                >
                                  <span
                                    className={cn(
                                      "h-4 w-4 rounded-full bg-white shadow-sm transition-transform",
                                      checked && "translate-x-5"
                                    )}
                                  />
                                </span>

                                <input
                                  type="checkbox"
                                  checked={checked}
                                  onChange={() =>
                                    togglePermission(permission.id)
                                  }
                                  className="sr-only"
                                  aria-label={`${permissionLabel(permission)} (${module.name})`}
                                />
                              </label>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="flex flex-col-reverse gap-2 border-t border-slate-100 bg-slate-50/70 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs text-slate-500">
                Changes take effect after saving.
              </p>

              <div className="flex flex-col-reverse gap-2 sm:flex-row">
                <Button
                  variant="secondary"
                  onClick={() =>
                    setSelectedPermissionIds(savedPermissionIds)
                  }
                  disabled={!dirty || saving}
                  icon={<RotateCcw size={15} />}
                >
                  Discard
                </Button>

                <Button
                  onClick={() => void savePermissions()}
                  loading={saving}
                  disabled={!dirty}
                  icon={<Save size={15} />}
                >
                  Save permissions
                </Button>
              </div>
            </div>
          </>
        )}
      </Card>

      {/* Add User modal */}
      <Modal
        open={showCreateForm}
        onClose={() => {
          if (!creating) setShowCreateForm(false);
        }}
        dismissible={!creating}
        title="Create User Account"
        description="Add a new team member and choose their role."
        footer={
          <>
            <Button
              variant="secondary"
              onClick={() => setShowCreateForm(false)}
              disabled={creating}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              form="create-user-form"
              loading={creating}
              icon={<UserPlus size={16} />}
            >
              Create account
            </Button>
          </>
        }
      >
        <form
          id="create-user-form"
          onSubmit={createStaff}
          className="space-y-5"
        >
          {createError && (
            <Alert tone="error">
              {createError}
            </Alert>
          )}

          <div className="rounded-2xl border border-brand-100 bg-brand-50/60 p-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white text-brand-700 shadow-sm">
                <Users size={20} />
              </div>
              <div>
                <p className="text-sm font-semibold text-slate-900">
                  New campus user
                </p>
                <p className="text-xs text-slate-500">
                  Account details and role assignment
                </p>
              </div>
            </div>
          </div>

          <div>
            <label
              htmlFor="create-user-role"
              className="mb-2 block text-sm font-semibold text-slate-700"
            >
              Assign role
            </label>

            <div className="relative">
              <select
                id="create-user-role"
                value={createRole}
                onChange={(event) =>
                  setCreateRole(event.target.value as UserRole)
                }
                className="h-12 w-full appearance-none rounded-xl border border-slate-200 bg-white px-4 pr-10 text-sm font-medium text-slate-800 outline-none transition focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10"
              >
                <option value="STAFF">Staff</option>
                <option value="KITCHEN_MANAGER">
                  Kitchen Manager
                </option>
              </select>
              <ChevronDown
                size={17}
                className="pointer-events-none absolute right-4 top-1/2 -translate-y-1/2 text-slate-400"
              />
            </div>

            <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
              {createRole === "STAFF" ? (
                <div className="flex items-start gap-2">
                  <ShieldCheck
                    size={17}
                    className="mt-0.5 shrink-0 text-brand-700"
                  />
                  <p className="text-xs leading-5 text-slate-600">
                    Staff members receive only the module permissions
                    assigned by Admin. You can configure their access
                    after creating the account.
                  </p>
                </div>
              ) : (
                <div className="flex items-start gap-2">
                  <ChefHat
                    size={17}
                    className="mt-0.5 shrink-0 text-amber-700"
                  />
                  <p className="text-xs leading-5 text-slate-600">
                    Kitchen Managers receive operational access. They
                    cannot create users, manage permissions or delete
                    stock-added items.
                  </p>
                </div>
              )}
            </div>
          </div>

          <div className="space-y-4">
            <Input
              label="Full name"
              value={fullName}
              onChange={(event) => setFullName(event.target.value)}
              placeholder="Enter full name"
              autoComplete="off"
              minLength={2}
              maxLength={150}
              required
            />

            <Input
              label="Email address"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="name@example.com"
              autoComplete="off"
              required
            />

            <Input
              label="Temporary password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              hint="At least 8 characters. Share it securely with the user."
              autoComplete="new-password"
              minLength={8}
              required
            />
          </div>
        </form>
      </Modal>

      {/* Unsaved changes confirmation */}
      <ConfirmDialog
        open={pendingSwitch !== null}
        tone="warning"
        title="Discard unsaved changes?"
        description={
          <>
            You changed {selectedStaff?.full_name ?? "this user's"} access
            without saving. Switching to{" "}
            <strong className="font-semibold text-slate-800">
              {pendingSwitch?.full_name}
            </strong>{" "}
            will discard those changes.
          </>
        }
        confirmLabel="Discard and switch"
        onConfirm={() => {
          const member = pendingSwitch;
          setPendingSwitch(null);

          if (member) void selectStaff(member);
        }}
        onCancel={() => setPendingSwitch(null)}
      />
    </div>
  );
}
