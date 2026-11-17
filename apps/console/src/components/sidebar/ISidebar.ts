import type { ITest } from '@/types/test/ITest';
export interface ISidebarProps {
    isOpen: boolean;
    tests: Array<ITest>;
    selectedTest: ITest | null;
    isLocked?: boolean;
}