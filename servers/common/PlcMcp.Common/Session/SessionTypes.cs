using System.Diagnostics;
using System.Globalization;
using System.Text.Json.Serialization;

namespace PlcMcp.Common.Session;

/// <summary>States of a platform session.</summary>
public static class SessionStates
{
    public const string Disconnected = "disconnected";
    public const string Connecting = "connecting";
    public const string Connected = "connected";
    public const string Compiling = "compiling";
    public const string Simulating = "simulating";
    public const string Error = "error";

    /// <summary>The console label of a state, the same text the agent prints.</summary>
    public static string Label(string state) => state switch
    {
        Disconnected => "[desconectado]",
        Connecting => "[conectando…]",
        Connected => "[conectado]",
        Compiling => "[compilando…]",
        Simulating => "[simulando…]",
        Error => "[error]",
        _ => throw new ArgumentOutOfRangeException(nameof(state), state, "Unknown session state."),
    };
}

/// <summary>State of the session as the servers report it.</summary>
public sealed class SessionStatus
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("state")]
    public string State { get; set; } = SessionStates.Disconnected;

    [JsonPropertyName("elapsed_s")]
    public double ElapsedS { get; set; }
}

/// <summary>Per-attempt time limit and number of retries of <see cref="SessionSupervisor"/>.</summary>
public sealed class SessionOptions
{
    public const string TimeoutVariable = "PLC_SESSION_TIMEOUT_S";
    public const string RetriesVariable = "PLC_SESSION_RETRIES";
    public const int DefaultTimeoutSeconds = 180;
    public const int DefaultRetries = 2;

    public SessionOptions(TimeSpan timeout, int retries)
    {
        Timeout = timeout;
        Retries = Math.Max(0, retries);
    }

    public TimeSpan Timeout { get; }

    public int Retries { get; }

    /// <summary>
    /// Reads the options the agent passes from <c>plc-agent.toml</c> as environment variables;
    /// a missing or invalid value falls back to the default.
    /// </summary>
    public static SessionOptions FromEnvironment(Func<string, string?>? read = null)
    {
        read ??= Environment.GetEnvironmentVariable;
        return new SessionOptions(
            TimeSpan.FromSeconds(Number(read(TimeoutVariable), DefaultTimeoutSeconds, 1)),
            Number(read(RetriesVariable), DefaultRetries, 0));
    }

    private static int Number(string? text, int fallback, int minimum) =>
        int.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out var value) && value >= minimum
            ? value
            : fallback;
}

/// <summary>Opens the engineering software. Injected so that tests can simulate it.</summary>
public interface ISessionLauncher
{
    /// <summary>
    /// Opens the session and returns the PIDs of the processes this call launched (none when
    /// the platform does not expose them). Only those PIDs may ever be closed by the supervisor.
    /// </summary>
    Task<IReadOnlyCollection<int>> LaunchAsync(CancellationToken cancellation);
}

/// <summary>Closes a process by PID. Injected so that tests never touch a real process.</summary>
public interface IProcessTerminator
{
    void Terminate(int pid);
}

/// <summary>The real terminator. The supervisor only hands it PIDs it registered itself.</summary>
public sealed class ProcessTerminator : IProcessTerminator
{
    public void Terminate(int pid)
    {
        try
        {
            using var process = Process.GetProcessById(pid);
            process.Kill();
            process.WaitForExit(30000);
        }
        catch (ArgumentException)
        {
            // The process already ended.
        }
        catch (InvalidOperationException)
        {
            // The process ended between the lookup and the kill.
        }
    }
}

/// <summary>Result of <see cref="SessionSupervisor.OpenAsync"/>.</summary>
public sealed class SessionOpenResult
{
    public SessionOpenResult(bool connected, int attempts, string message, string lastFailure = "")
    {
        Connected = connected;
        Attempts = attempts;
        Message = message;
        LastFailure = lastFailure;
    }

    public bool Connected { get; }

    public int Attempts { get; }

    /// <summary>Text for the engineer, in Spanish; empty when connected.</summary>
    public string Message { get; }

    /// <summary>What the last failed attempt reported (exception text or time limit), in English.</summary>
    public string LastFailure { get; }
}
