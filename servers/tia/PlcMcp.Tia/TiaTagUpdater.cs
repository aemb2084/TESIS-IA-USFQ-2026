using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>
    /// The tag operations of TIA Portal that <c>update_tags</c> needs. Every call opens the
    /// project first if it is not the open one. The real implementation talks to Openness.
    /// </summary>
    public interface ITiaTagEngine
    {
        /// <summary>The names of the PLC tags of every tag table.</summary>
        IReadOnlyList<string> TagNames(string projectPath);

        /// <summary>Gives a PLC tag another name; the logic that uses it keeps using it.</summary>
        void RenameTag(string projectPath, string name, string newName);

        /// <summary>Writes the comment of a PLC tag in every language of the project.</summary>
        void SetTagComment(string projectPath, string name, string comment);

        /// <summary>Saves the project, so that another session finds the change.</summary>
        void Save(string projectPath);
    }

    /// <summary>
    /// <c>update_tags</c> of mcp-tia: a PLC tag gets a new name, a comment or both through
    /// Openness. A tag that cannot be changed is an error of its own; the others are attended.
    /// It does not compile: after a rename TIA Portal marks the blocks that use the tag as
    /// inconsistent until <c>compile_project</c> runs.
    /// </summary>
    public sealed class TiaTagUpdater
    {
        /// <summary>What the language model reads about the tool.</summary>
        public const string Description =
            "update_tags: give PLC tags of a TIA Portal V20 project a new name, a comment or both. "
            + "The logic that uses a renamed tag keeps using it under its new name. Returns updated "
            + "(name, new_name, renamed, commented), not_updated and errors; a tag that is not in the "
            + "project or a name already in use is an error of that tag and the others are still "
            + "changed. Run compile_project after. Do not use it to create or delete tags.";

        private const string Platform = Platforms.Tia;

        private readonly ITiaTagEngine _engine;
        private readonly Func<Task<SessionOpenResult>> _openSession;
        private readonly Action<string> _log;

        public TiaTagUpdater(ITiaTagEngine engine, Func<Task<SessionOpenResult>> openSession, Action<string> log)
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
            var session = await _openSession().ConfigureAwait(false);
            if (!session.Connected)
            {
                result.Errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, session.Message));
                return result;
            }
            try
            {
                var names = _engine.TagNames(input.ProjectPath).ToList();
                foreach (var tag in input.Tags)
                {
                    Update(input.ProjectPath, tag, names, result);
                }
                if (result.Updated.Count > 0)
                {
                    _engine.Save(input.ProjectPath);
                }
            }
            catch (Exception error)
            {
                result.Errors.Add(ProjectErrors.Other(Platform, Messages.TagsNotRead(Platform), BlockToolInputs.OneLine(error)));
            }
            _log($"[{Platform}] update_tags: {result.Updated.Count} updated, {result.NotUpdated.Count} not updated, {result.Errors.Count} errors");
            return result;
        }

        private void Update(string project, TagUpdate tag, List<string> names, UpdateTagsResult result)
        {
            var position = names.FindIndex(known => string.Equals(known, tag.Name, StringComparison.OrdinalIgnoreCase));
            if (position < 0)
            {
                result.Errors.Add(ProjectErrors.Other(Platform, Messages.TagNotInProject(tag.Name)));
                return;
            }
            var name = names[position];
            var rename = tag.NewName != null && !string.Equals(tag.NewName, name, StringComparison.Ordinal);
            if (rename && !TagUpdate.IsValidName(tag.NewName!))
            {
                result.Errors.Add(ProjectErrors.Other(Platform, Messages.TagNameNotValid(tag.NewName!)));
                return;
            }
            if (rename && names.Where((_, index) => index != position).Any(known => string.Equals(known, tag.NewName, StringComparison.OrdinalIgnoreCase)))
            {
                result.Errors.Add(ProjectErrors.Other(Platform, Messages.TagNameInUse(name, tag.NewName!)));
                return;
            }
            var updated = new UpdatedTag { Name = tag.Name, NewName = name };
            try
            {
                // The comment first, on the name the project has: a rename that fails loses nothing.
                if (tag.Comment != null)
                {
                    _engine.SetTagComment(project, name, tag.Comment);
                    updated.Commented = true;
                }
                if (rename)
                {
                    _engine.RenameTag(project, name, tag.NewName!);
                    names[position] = tag.NewName!;
                    updated.NewName = tag.NewName!;
                    updated.Renamed = true;
                }
            }
            catch (Exception error)
            {
                result.Errors.Add(ProjectErrors.Other(Platform, Messages.TagNotUpdated(Platform, name), BlockToolInputs.OneLine(error)));
            }
            if (updated.Renamed || updated.Commented)
            {
                result.Updated.Add(updated);
            }
        }
    }
}
