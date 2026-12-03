package io.github.faradox.murmur.recorder;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.util.Log;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/**
 * Runs the {@link Syncer} whenever there is a network, also with the app closed and after a reboot.
 * JobScheduler retries with exponential backoff when a run asks for it.
 */
public class SyncJobService extends JobService {

    private static final String TAG = "MurmurSync";
    private static final int JOB_ID = 4712;
    private static final long INITIAL_BACKOFF_MS = 30_000;

    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private Future<?> running;

    /** Queue a sync run. Cheap to call often: a pending run is not scheduled twice. */
    static void schedule(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        if (scheduler == null || scheduler.getPendingJob(JOB_ID) != null) {
            return;
        }
        JobInfo job = new JobInfo.Builder(JOB_ID, new ComponentName(context, SyncJobService.class))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setBackoffCriteria(INITIAL_BACKOFF_MS, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
            .setPersisted(true)
            .build();
        if (scheduler.schedule(job) != JobScheduler.RESULT_SUCCESS) {
            Log.e(TAG, "Could not schedule the sync job");
        }
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        running = executor.submit(() -> {
            Syncer.Result result = new Syncer(this).run();
            jobFinished(params, result == Syncer.Result.RETRY);
        });
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        if (running != null) {
            running.cancel(true);
        }
        // Constraints lost (e.g. network gone): try again later.
        return true;
    }

    @Override
    public void onDestroy() {
        executor.shutdownNow();
        super.onDestroy();
    }
}
