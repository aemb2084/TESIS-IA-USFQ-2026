using System;
using System.Collections.Generic;
using Siemens.Engineering.SW.Tags;

namespace PlcMcp.Tia
{
    /// <summary>The tag operations of <see cref="OpennessEngine"/> (<c>update_tags</c>).</summary>
    internal sealed partial class OpennessEngine : ITiaTagEngine
    {
        public IReadOnlyList<string> TagNames(string projectPath) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            var names = new List<string>();
            foreach (var tag in AllTags(Software().TagTableGroup))
            {
                names.Add(tag.Name);
            }
            return (IReadOnlyList<string>)names;
        });

        public void RenameTag(string projectPath, string name, string newName) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            FindTag(name).Name = newName;
            return true;
        });

        public void SetTagComment(string projectPath, string name, string comment) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            // One text per language of the project: all of them get the comment.
            foreach (var item in FindTag(name).Comment.Items)
            {
                item.Text = comment;
            }
            return true;
        });

        void ITiaTagEngine.Save(string projectPath) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            Project.Save();
            return true;
        });

        private PlcTag FindTag(string name)
        {
            foreach (var tag in AllTags(Software().TagTableGroup))
            {
                if (string.Equals(tag.Name, name, StringComparison.OrdinalIgnoreCase))
                {
                    return tag;
                }
            }
            throw new InvalidOperationException($"The PLC has no tag named {name}.");
        }

        private static IEnumerable<PlcTag> AllTags(PlcTagTableGroup group)
        {
            foreach (var table in group.TagTables)
            {
                foreach (var tag in table.Tags)
                {
                    yield return tag;
                }
            }
            foreach (var child in group.Groups)
            {
                foreach (var tag in AllTags(child))
                {
                    yield return tag;
                }
            }
        }
    }
}
