import { env } from '../config/env';
import { httpAdapter } from './httpAdapter';
import { mockAdapter } from './mockAdapter';
import type { ApiService } from './types';

/**
 * Single data-access entry point used by all screens and contexts.
 * Switch between mock data and the FastAPI backend via VITE_USE_MOCK_API.
 */
export const api: ApiService = env.useMockApi ? mockAdapter : httpAdapter;
