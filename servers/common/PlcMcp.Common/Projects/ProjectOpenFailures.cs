using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Projects;

/// <summary>
/// Why the engineering software did not open a project. One cause is recognised by the text of
/// the manufacturer: the project is already open in another instance (the engineer's own
/// TIA Portal or Studio 5000). The engineer is asked to close it there; the agent never closes
/// or kills a program it did not start. Any other cause keeps the message of the caller.
/// </summary>
public static class ProjectOpenFailures
{
    // TIA Portal V20, measured: "... cannot be accessed. It has already been opened by user
    // TEST on computer ...".
    private const string AlreadyOpened = "already been opened";

    /// <summary>Whether the original text says another instance has the project open.</summary>
    public static bool IsOpenElsewhere(string? original) =>
        original != null && original.IndexOf(AlreadyOpened, StringComparison.OrdinalIgnoreCase) >= 0;

    /// <summary>
    /// The error of a project that was not opened: the cause when it is recognised, otherwise
    /// <paramref name="otherwise"/>. The original text is always kept.
    /// </summary>
    public static PlcError Error(string platform, string original, string otherwise) =>
        ProjectErrors.Other(
            platform,
            IsOpenElsewhere(original) ? Messages.ProjectOpenElsewhere(platform) : otherwise,
            original);
}
