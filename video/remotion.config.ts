/** Remotion CLI settings: H.264 MP4 with no audio track, for posting to X. */
import { Config } from '@remotion/cli/config';

Config.setEntryPoint('src/index.ts');
Config.setCodec('h264');
Config.setMuted(true);
