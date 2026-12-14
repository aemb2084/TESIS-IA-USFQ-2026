namespace PlcMcp.Logix;

/// <summary>
/// The operations of Studio 5000 that C5 needs over the open project: partial export, partial
/// import and import of rungs into a routine. The real implementation talks to the SDK.
/// </summary>
public interface ILogixBlockEngine
{
    /// <summary>Opens the project unless it is already the open one.</summary>
    Task EnsureOpenAsync(string acdPath);

    /// <summary>Saves the open project, so that another session finds what was imported.</summary>
    Task SaveAsync();

    /// <summary>L5X text of what an XPath of the open project selects.</summary>
    Task<string> ExportAsync(string xPath);

    /// <summary>Partial import of L5X content under an XPath of the open project.</summary>
    Task<LogixImportResult> ImportAsync(string xPath, string l5x);

    /// <summary>
    /// Imports the rungs of an L5X file into a routine at <paramref name="position"/>, replacing
    /// <paramref name="replace"/> existing rungs from there (0 inserts).
    /// </summary>
    Task<LogixImportResult> ImportRungsAsync(string routineXPath, uint position, uint replace, string l5x);
}
