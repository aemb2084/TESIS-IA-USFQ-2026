using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix;

/// <summary>
/// <c>update_tags</c> of mcp-logix. The Logix Designer SDK has no operation to rename or to
/// delete a tag, only partial export and import: the description of a controller tag is written
/// by importing the tag again with it, and a new name comes back in <c>not_updated</c> with the
/// instruction for the engineer. It does not build the project.
/// </summary>
public sealed class LogixTagUpdater
{
    /// <summary>What the language model reads about the tool.</summary>
    public const string Description =
        "update_tags: write the description of controller tags of a Studio 5000 Logix Designer V38 "
        + "project. The SDK cannot rename a tag: a new_name is never applied and comes back in "
        + "not_updated with the manual instruction for the engineer. Returns updated (name, "
        + "new_name, renamed, commented), not_updated and errors; a tag that is not in the project "
        + "is an error of that tag and the others are still changed. Do not use it to create or "
        + "delete tags.";

    private const string Platform = Platforms.Logix;
    private const string TagsPath = "Controller/Tags";

    private readonly ILogixBlockEngine _engine;
    private readonly Func<Func<Task>, Task<SessionOpenResult>> _openSession;
    private readonly Action<string> _log;

    public LogixTagUpdater(ILogixBlockEngine engine, Func<Func<Task>, Task<SessionOpenResult>> openSession, Action<string> log)
    {
        _engine = engine;
        _openSession = openSession;
        _log = log;
    }

    public async Task<UpdateTagsResult> UpdateAsync(UpdateTagsInput input)
    {
        var result = new UpdateTagsResult();
        var wrong = BlockToolInputs.Check(Platform, input.Platform, input.ProjectPath);
        if (wrong != null)
        {
            result.Errors.Add(wrong);
            return result;
        }
        try
        {
            var session = await _openSession(() => _engine.EnsureOpenAsync(input.ProjectPath)).ConfigureAwait(false);
            if (!session.Connected)
            {
                result.Errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, session.Message));
                return result;
            }
            var exported = XDocument.Parse(await _engine.ExportAsync(TagsPath).ConfigureAwait(false));
            var tags = (exported.Descendants("Tags").FirstOrDefault(element => (string?)element.Attribute("Use") == "Target")
                ?? exported.Descendants("Tags").FirstOrDefault()
                ?? new XElement("Tags")).Elements("Tag").ToList();
            foreach (var tag in input.Tags)
            {
                await UpdateAsync(tag, tags, result).ConfigureAwait(false);
            }
            if (result.Updated.Count > 0)
            {
                await _engine.SaveAsync().ConfigureAwait(false);
            }
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            result.Errors.Add(ProjectErrors.Other(Platform, Messages.TagsNotRead(Platform), BlockToolInputs.OneLine(error)));
        }
        _log($"[{Platform}] update_tags: {result.Updated.Count} updated, {result.NotUpdated.Count} not updated, {result.Errors.Count} errors");
        return result;
    }

    private async Task UpdateAsync(TagUpdate tag, List<XElement> tags, UpdateTagsResult result)
    {
        var found = tags.FirstOrDefault(candidate => string.Equals(Name(candidate), tag.Name, StringComparison.OrdinalIgnoreCase));
        if (found == null)
        {
            result.Errors.Add(ProjectErrors.Other(Platform, Messages.TagNotInProject(tag.Name)));
            return;
        }
        var name = Name(found);
        if (tag.Comment != null)
        {
            // The tag as the project has it, with its description first as the L5X schema asks.
            found.Elements("Description").Remove();
            if (tag.Comment.Length > 0)
            {
                found.AddFirst(new XElement("Description", new XCData(tag.Comment)));
            }
            var imported = await _engine.ImportAsync(TagsPath, L5xWriter.TagImport(name, found)).ConfigureAwait(false);
            if (imported.Ok)
            {
                result.Updated.Add(new UpdatedTag { Name = tag.Name, NewName = name, Commented = true });
            }
            else
            {
                result.Errors.Add(ProjectErrors.Other(Platform, Messages.TagNotUpdated(Platform, name), imported.OriginalMessage));
            }
        }
        if (tag.NewName != null && !string.Equals(tag.NewName, name, StringComparison.Ordinal))
        {
            result.NotUpdated.Add(new NotUpdatedTag { Name = name, ManualInstruction = Messages.TagRenameManual(name, tag.NewName) });
        }
    }

    private static string Name(XElement element) => (string?)element.Attribute("Name") ?? "";
}
